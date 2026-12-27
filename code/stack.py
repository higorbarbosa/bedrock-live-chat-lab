"""Generate an isolated stack. No dependencies on other labs."""
from pathlib import Path
import json

def template(n):
    resources={}
    def add(k,typ,**props):
        resources[k]=dict(Type='AWS::'+typ,Properties=props)
        return {'Ref':k}
    def attr(k,key='Arn'):
        return {'Fn::GetAtt':[k,key]}
    def sub(s):
        return {'Fn::Sub':s.replace('@{','${')}
    def allow(a,r):
        return dict(Effect='Allow',Action=a,Resource=r)
    site=add('Site','Amplify::App',Name=n,Platform='WEB')
    add('Main','Amplify::Branch',AppId=attr('Site','AppId'),BranchName='main',EnableAutoBuild=False)
    url=sub('https://main.@{Site.DefaultDomain}')
    pool=add('Pool','Cognito::UserPool',UserPoolName=n,
             AdminCreateUserConfig=dict(AllowAdminCreateUserOnly=True),MfaConfiguration='OFF')
    app=add('Client','Cognito::UserPoolClient',UserPoolId=pool,ClientName=n,GenerateSecret=False,
            ExplicitAuthFlows=['ALLOW_USER_PASSWORD_AUTH','ALLOW_REFRESH_TOKEN_AUTH'],AccessTokenValidity=1)
    db=add('Data','DynamoDB::Table',TableName=n,BillingMode='PAY_PER_REQUEST',
           KeySchema=[dict(AttributeName='pk',KeyType='HASH')],
           AttributeDefinitions=[dict(AttributeName='pk',AttributeType='S')],
           TimeToLiveSpecification=dict(AttributeName='expires',Enabled=True))
    guard=add('Guard','Bedrock::Guardrail',Name=n,BlockedInputMessaging='This topic is outside the travel demo.',
              BlockedOutputsMessaging='Response blocked by the travel demo.',
              WordPolicyConfig=dict(WordsConfig=[dict(Text='ORBITBAN')]))
    ws=add('Socket','ApiGatewayV2::Api',Name=n,ProtocolType='WEBSOCKET',RouteSelectionExpression='$request.body.action')
    http=add('Tickets','ApiGatewayV2::Api',Name=n+'-tickets',ProtocolType='HTTP',
             CorsConfiguration=dict(AllowOrigins=[url],AllowHeaders=['authorization','content-type'],AllowMethods=['POST']))
    auth=add('Jwt','ApiGatewayV2::Authorizer',ApiId=http,Name='Cognito',AuthorizerType='JWT',
             IdentitySource=['$request.header.Authorization'],JwtConfiguration=dict(Audience=[app],
             Issuer=sub('https://cognito-idp.us-east-1.amazonaws.com/@{Pool}')))
    common=[allow(['dynamodb:GetItem','dynamodb:PutItem','dynamodb:UpdateItem','dynamodb:DeleteItem'],attr('Data')),
            allow('execute-api:ManageConnections',sub('arn:aws:execute-api:us-east-1:@{AWS::AccountId}:@{Socket}/lab/POST/@connections/*')),
            allow(['xray:PutTraceSegments','xray:PutTelemetryRecords'],'*')]
    def function(k,extra,env,timeout):
        logs=k+'Logs'
        add(logs,'Logs::LogGroup',LogGroupName='/aws/lambda/'+n+'-'+k,RetentionInDays=1)
        add(k+'Role','IAM::Role',AssumeRolePolicyDocument=dict(Version='2012-10-17',Statement=[
            dict(Effect='Allow',Principal=dict(Service='lambda.amazonaws.com'),Action='sts:AssumeRole')]),
            Policies=[dict(PolicyName='chat',PolicyDocument=dict(Version='2012-10-17',Statement=common+extra+
                [allow(['logs:CreateLogStream','logs:PutLogEvents'],attr(logs))]))])
        return add(k,'Lambda::Function',FunctionName=n+'-'+k,Role=attr(k+'Role'),Runtime='python3.13',
                   Handler='index.'+k.lower(),Code=dict(ZipFile=Path(__file__).with_name('chat.py').read_text()),
                   MemorySize=512,Timeout=timeout,TracingConfig=dict(Mode='Active'),
                   Environment=dict(Variables=dict(TABLE=db,API=sub('https://@{Socket}.execute-api.us-east-1.amazonaws.com/lab'),**env)))
    worker=function('Worker',[allow(['bedrock:InvokeModel','bedrock:InvokeModelWithResponseStream'],
        [sub('arn:aws:bedrock:us-east-1:@{AWS::AccountId}:inference-profile/us.amazon.nova-lite-v1:0'),
         'arn:aws:bedrock:us-*::foundation-model/amazon.nova-lite-v1:0']),
        allow('bedrock:ApplyGuardrail',attr('Guard','GuardrailArn'))],dict(GUARD=attr('Guard','GuardrailId')),90)
    add('NoReplay','Lambda::EventInvokeConfig',FunctionName=worker,Qualifier='$LATEST',MaximumRetryAttempts=0,MaximumEventAgeInSeconds=60)
    fn=function('Router',[allow('lambda:InvokeFunction',attr('Worker'))],dict(WORKER=worker,ORIGIN=url),15)
    for k,api in [('Socket',ws),('Tickets',http)]:
        add(k+'Invoke','Lambda::Permission',Action='lambda:InvokeFunction',FunctionName=fn,Principal='apigateway.amazonaws.com',
            SourceArn=sub('arn:aws:execute-api:us-east-1:@{AWS::AccountId}:@{'+k+'}/*'))
        integ=add(k+'Integration','ApiGatewayV2::Integration',ApiId=api,IntegrationType='AWS_PROXY',IntegrationMethod='POST',
                  IntegrationUri=sub('arn:aws:apigateway:us-east-1:lambda:path/2015-03-31/functions/@{Router.Arn}/invocations'),
                  **({'PayloadFormatVersion':'2.0'} if k=='Tickets' else {}))
        keys=['$connect','$disconnect','sendMessage','cancel','history','$default'] if k=='Socket' else ['POST /ticket']
        routes=[]
        for i,key in enumerate(keys):
            rid=k+'Route'+str(i)
            routes.append(rid)
            add(rid,'ApiGatewayV2::Route',ApiId=api,RouteKey=key,Target={'Fn::Join':['/', ['integrations',integ]]},
                **(dict(AuthorizationType='JWT',AuthorizerId=auth,AuthorizationScopes=['aws.cognito.signin.user.admin']) if k=='Tickets' else dict(AuthorizationType='NONE')))
        add(k+'Stage','ApiGatewayV2::Stage',ApiId=api,StageName='lab',AutoDeploy=True,
            DefaultRouteSettings=dict(ThrottlingBurstLimit=10,ThrottlingRateLimit=5))
        resources[k+'Stage']['DependsOn']=routes
    add('Board','CloudWatch::Dashboard',DashboardName=n,DashboardBody=json.dumps(dict(widgets=[
        dict(type='metric',x=i*12,y=0,width=12,height=8,properties=dict(region='us-east-1',period=60,stat=stat,title=title,
        metrics=[['AWS/Lambda',m,'FunctionName',n+'-'+k] for k in ('Router','Worker') for m in metrics]))
        for i,(title,stat,metrics) in enumerate([('Invocations and errors','Sum',['Invocations','Errors']),('Duration (ms)','Average',['Duration'])])])))
    out=dict(SiteId=attr('Site','AppId'),Url=url,Pool=pool,Client=app,Socket=ws,Tickets=http,Guard=attr('Guard','GuardrailId'))
    return dict(Resources=resources,Outputs={k:dict(Value=v) for k,v in out.items()})
