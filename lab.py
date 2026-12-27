import boto3, json, time, sys, secrets, getpass, urllib.request, zipfile, io
from pathlib import Path
sys.path.insert(0,'code')
from stack import template
session=boto3.Session(region_name='us-east-1')
cf=session.client('cloudformation')
file=Path('.live.json')
cmd=sys.argv[1]
if cmd=='create':
    if file.exists():sys.exit('Inventory exists. Check status first.')
    name='trip-'+secrets.token_hex(4)
    print('Creating',name,flush=True)
    sid=cf.create_stack(StackName=name,TemplateBody=json.dumps(template(name)),Capabilities=['CAPABILITY_IAM'])['StackId']
    file.write_text(json.dumps(dict(name=name,sid=sid)))
    cf.get_waiter('stack_create_complete').wait(StackName=sid,WaiterConfig=dict(Delay=5,MaxAttempts=100))
d=json.loads(file.read_text())
sid,name=d['sid'],d['name']
if cmd=='delete':
    print('Removing only',name,flush=True)
    cf.delete_stack(StackName=sid)
    cf.get_waiter('stack_delete_complete').wait(StackName=sid,WaiterConfig=dict(Delay=5,MaxAttempts=110))
s=cf.describe_stacks(StackName=sid)['Stacks'][0]
print(name,s['StackStatus'],'us-east-1')
if cmd in ('status','create','delete','verify'):
    items=cf.list_stack_resources(StackName=sid)['StackResourceSummaries']
    for x in items:print(x['LogicalResourceId'].ljust(22),x['ResourceStatus'])
    print(len(items),'resources')
    sys.exit()
if s['StackStatus'] not in ('CREATE_COMPLETE','UPDATE_COMPLETE'):sys.exit('Inspect CloudFormation events')
d.update({x['OutputKey']:x['OutputValue'] for x in s['Outputs']})
if cmd=='user':
    c=session.client('cognito-idp')
    a=dict(UserPoolId=d['Pool'],Username='traveler')
    password=getpass.getpass('Choose a unique 16+ character lab password (Aa1!): ')
    if len(password)<16:sys.exit('Too short')
    c.admin_create_user(**a,MessageAction='SUPPRESS',TemporaryPassword=password)
    c.admin_set_user_password(**a,Password=password,Permanent=True)
    print('traveler',c.admin_get_user(**a)['UserStatus'])
elif cmd=='host':
    amp=session.client('amplify')
    target=dict(appId=d['SiteId'],branchName='main')
    job=amp.create_deployment(**target)
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        for f in Path('web').glob('*.*'):z.write(f,f.name)
        z.writestr('config.json',json.dumps({k:d[k] for k in ['Client','Socket','Tickets']}))
    try:
        with urllib.request.urlopen(urllib.request.Request(job['zipUploadUrl'],data=buf.getvalue(),method='PUT',
                 headers={'Content-Type':'application/zip'}),timeout=45) as res:print('Uploaded',res.status)
    except Exception:sys.exit('Check Amplify branch and retry')
    target['jobId']=job['jobId']
    amp.start_deployment(**target)
    for _ in range(60):
        status=amp.get_job(**target)['job']['summary']['status']
        print(status,flush=True)
        if status=='SUCCEED':print(d['Url']);break
        if status in ('FAILED','CANCELLED'):sys.exit('Inspect Amplify')
        time.sleep(4)
elif cmd=='routes':
    api=session.client('apigatewayv2')
    for k in ['Tickets','Socket']:
        print(k,d[k])
        for r in api.get_routes(ApiId=d[k])['Items']:
            print('  ',r['RouteKey'].ljust(16),r['AuthorizationType'],r['Target'])
    print('WebSocket ticket checked by the $connect Lambda')
    print('Guardrail',d['Guard'],'DRAFT')
elif cmd=='state':
    for x in session.resource('dynamodb').Table(name).scan(ConsistentRead=True)['Items']:
        kind=x['pk'].split('#')[0]
        print(kind,'expires',x.get('expires'),x.get('status',''),len(x.get('messages',[])),'messages')
elif cmd=='logs':
    for x in session.client('logs').filter_log_events(logGroupName='/aws/lambda/'+name+'-Worker',filterPattern='{ $.mode = "*" }')['events'][-12:]:
        r=json.loads(x['message'])
        print(r['mode'].ljust(10),r['status'].ljust(14),'chunks',r['chunks'],'first ms',r['first'],'total ms',r['duration'],'in/out',r['tokens'])
