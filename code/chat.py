"""One authenticated browser per conversation. Synthetic prompts only."""
import json, os, secrets, time, re, hashlib
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
env=os.environ
db=boto3.resource('dynamodb').Table(env['TABLE'])
gateway=boto3.client('apigatewaymanagementapi',endpoint_url=env['API'])
runtime=boto3.client('bedrock-runtime',config=Config(retries={'total_max_attempts':1},read_timeout=30))
def now():return int(time.time())
def read(pk):
    x=db.get_item(Key={'pk':pk},ConsistentRead=True).get('Item',{})
    return x if x.get('expires',0)>now() else {}
def put(pk,**kw):
    db.put_item(Item=dict(pk=pk,expires=now()+3600,**kw))
def post(cid,**kw):
    gateway.post_to_connection(ConnectionId=cid,Data=json.dumps(kw).encode())
def digest(t):return hashlib.sha256(t.encode()).hexdigest()
def router(event,context):
    rc=event['requestContext']
    route=rc['routeKey']
    ok={'statusCode':200,'body':'ok'}
    denied={'statusCode':403,'body':'Denied'}
    if route=='POST /ticket':
        sub=rc['authorizer']['jwt']['claims']['sub']
        ticket=secrets.token_urlsafe(32)
        db.put_item(Item=dict(pk='ticket#'+digest(ticket),owner=sub,expires=now()+45))
        return dict(statusCode=200,headers={'Cache-Control':'no-store'},body=json.dumps(dict(ticket=ticket)))
    cid=rc['connectionId']
    key='conn#'+cid
    if route=='$connect':
        headers={k.lower():v for k,v in event['headers'].items()}
        if headers.get('origin')!=env['ORIGIN']:return denied
        ticket=(event.get('queryStringParameters') or {}).get('ticket','')
        row=db.delete_item(Key={'pk':'ticket#'+digest(ticket)},ReturnValues='ALL_OLD').get('Attributes',{})
        if row.get('expires',0)<=now():return denied
        put(key,owner=row['owner'])
        return ok
    if route=='$disconnect':
        db.delete_item(Key={'pk':key})
        return ok
    conn=read(key)
    if not conn:return denied
    body=json.loads(event['body'])
    sid=body.get('session','')
    if not re.fullmatch('[a-f0-9-]{36}',sid):return denied
    pk=conn['owner']+'#'+sid
    history='history#'+pk
    if route=='history':
        post(cid,event='history',connection=cid,messages=read(history).get('messages',[]))
        return ok
    rid=body.get('id','')
    if not re.fullmatch('[a-f0-9-]{36}',rid):return denied
    job='job#'+pk+'#'+rid
    if route=='cancel':
        db.update_item(Key={'pk':job},UpdateExpression='SET #s=:stop',ConditionExpression='#s=:run',
            ExpressionAttributeNames={'#s':'status'},ExpressionAttributeValues={':stop':'cancelled',':run':'running'})
        return ok
    mode=body.get('mode')
    prompt=body.get('prompt','').strip()
    if route!='sendMessage' or mode not in ('buffered','stream','guarded','fault') or not 0<len(prompt)<=500:
        post(cid,event='end',id=rid,status='invalid')
        return ok
    db.put_item(Item=dict(pk=job,expires=now()+3600,status='running'),ConditionExpression='attribute_not_exists(pk)')
    boto3.client('lambda').invoke(FunctionName=env['WORKER'],InvocationType='Event',
        Payload=json.dumps(dict(cid=cid,history=history,job=job,prompt=prompt,id=rid,mode=mode)).encode())
    return ok

def worker(e,context):
    start=time.monotonic()
    elapsed=lambda:round((time.monotonic()-start)*1000)
    cid,mode,jid=e['cid'],e['mode'],e['job']
    data=dict(mode=mode,chunks=0,first=None,tokens=None,status='error')
    answer=''
    stream=None
    def active():
        return read(jid).get('status')=='running' and bool(read('conn#'+cid))
    def emit(text):
        nonlocal answer
        if not text:return
        answer+=text
        data['chunks']+=1
        if data['first'] is None:data['first']=elapsed()
        post(cid,event='delta',id=e['id'],seq=data['chunks'],text=text)
    try:
        if not active():return
        past=read(e['history']).get('messages',[])
        messages=past+[dict(role='user',content=[dict(text=e['prompt'])])]
        args=dict(modelId='us.amazon.nova-lite-v1:0',messages=messages,
            system=[{'text':'You are a travel planner. Write concise plain text with numbered days. Avoid markdown. Use estimates, not live quotes.'}],
            inferenceConfig={'maxTokens':640,'temperature':0})
        post(cid,event='start',id=e['id'],turns=len(past)//2)
        stop=''
        if mode=='buffered':
            r=runtime.converse(**args)
            usage=r['usage']
            stop=r['stopReason']
            if active():emit(r['output']['message']['content'][0]['text'])
        else:
            if mode=='guarded':
                args['guardrailConfig']=dict(guardrailIdentifier=env['GUARD'],guardrailVersion='DRAFT',streamProcessingMode='SYNCHRONOUS')
            stream=runtime.converse_stream(**args)['stream']
            buf=''
            last=elapsed()
            usage={}
            for event in stream:
                if 'metadata' in event:usage=event['metadata']['usage']
                if 'messageStop' in event:stop=event['messageStop']['stopReason']
                if any(k.endswith('Exception') for k in event):raise RuntimeError('stream error')
                buf+=event.get('contentBlockDelta',{}).get('delta',{}).get('text','')
                if buf and (not answer or elapsed()-last>=160 or stop):
                    if not active():break
                    emit(buf)
                    buf=''
                    last=elapsed()
                    if mode=='fault' and data['chunks']==5:
                        data['status']='interrupted'
                        return
            if buf and active():emit(buf)
        if usage:data['tokens']=[usage['inputTokens'],usage['outputTokens']]
        if not active():
            data['status']='cancelled'
            return
        data['status']={'end_turn':'complete','max_tokens':'truncated','guardrail_intervened':'blocked','content_filtered':'blocked'}.get(stop,'incomplete')
        if data['status']=='complete' and answer:
            put(e['history'],messages=(messages+[dict(role='assistant',content=[dict(text=answer)])])[-6:])
    except Exception as exc:
        data['status']='error'
        data['reason']=exc.response['Error']['Code'] if isinstance(exc,ClientError) else type(exc).__name__
    finally:
        if stream is not None:stream.close()
        data['duration']=elapsed()
        if read(jid).get('status')=='cancelled':data['status']='cancelled'
        put(jid,status=data['status'])
        print(json.dumps(data))
        try:post(cid,event='end',id=e['id'],**data)
        except gateway.exceptions.GoneException:pass
