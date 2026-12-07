"""Fake Codex app-server used ONLY by automated tests."""
import json, sys

sys.stdin.reconfigure(encoding='utf-8')

def emit(obj):
    print(json.dumps(obj),flush=True)

for line in sys.stdin:
    msg=json.loads(line)
    method=msg.get('method')
    rid=msg.get('id')
    if method=='initialize':
        emit({'id':rid,'result':{'userAgent':'fake-test'}})
    elif method=='model/list':
        emit({'id':rid,'result':{'data':[{'model':'test-default','isDefault':True},{'model':'test-alternate'}]}})
    elif method=='thread/start':
        emit({'id':rid,'result':{'thread':{'id':'test-thread-1','status':{'type':'idle'}}}})
    elif method=='turn/start':
        tid=msg['params']['threadId']
        emit({'id':rid,'result':{'turn':{'id':'test-turn','status':'inProgress'}}})
        emit({'method':'turn/started','params':{'threadId':tid,'turn':{'id':'test-turn','status':'inProgress'}}})
        emit({'method':'item/agentMessage/delta','params':{'threadId':tid,'delta':'测试已收到'}})
        if '审批' in msg['params']['input'][0]['text']:
            emit({'id':500,'method':'item/commandExecution/requestApproval','params':{'threadId':tid,'turnId':'test-turn','itemId':'cmd-1','command':'echo hello','cwd':'C:\\temp'}})
        elif '失败' in msg['params']['input'][0]['text']:
            emit({'method':'turn/completed','params':{'threadId':tid,'turn':{'id':'test-turn','status':'failed','error':{'message':'fake failure'}}}})
        else:
            emit({'method':'turn/completed','params':{'threadId':tid,'turn':{'id':'test-turn','status':'completed'}}})
    elif rid==500 and 'result' in msg:
        emit({'method':'serverRequest/resolved','params':{'threadId':'test-thread-1','requestId':500}})
        emit({'method':'turn/completed','params':{'threadId':'test-thread-1','turn':{'id':'test-turn','status':'completed'}}})
