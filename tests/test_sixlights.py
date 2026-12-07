import json, pathlib, sys, time, threading, unittest
from urllib.request import Request, urlopen

ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from bridge import Bridge, status_from_runtime
from server import DashboardHandler, ThreadingHTTPServer

FAKE=str(pathlib.Path(__file__).with_name('fake_codex.py'))

def wait_for(fn, timeout=2):
    deadline=time.time()+timeout
    while time.time()<deadline:
        if fn():return True
        time.sleep(.02)
    return False

class TestStates(unittest.TestCase):
    def test_runtime_mappings(self):
        self.assertEqual(status_from_runtime({'type':'active','activeFlags':['waitingOnApproval']}),'approval')
        self.assertEqual(status_from_runtime({'type':'active','activeFlags':[]}),'running')
        self.assertEqual(status_from_runtime({'type':'idle'}),'idle')
        self.assertEqual(status_from_runtime({'type':'notLoaded'}),'unknown')
        self.assertEqual(status_from_runtime(None),'unknown')

class TestBridge(unittest.TestCase):
    def setUp(self):
        self.bridge=Bridge()
        self.bridge.start([sys.executable,FAKE])
        self.assertTrue(self.bridge.snapshot()['connected'])

    def tearDown(self):
        self.bridge.close()

    def test_completion(self):
        tid=self.bridge.create(0)
        self.assertEqual(tid,'test-thread-1')
        self.bridge.send_text(0,'你好')
        self.assertTrue(wait_for(lambda:self.bridge.slots[0]['status']=='complete'))
        self.assertEqual(self.bridge.slots[0]['message'],'测试已收到')

    def test_failure(self):
        self.bridge.create(0)
        self.bridge.send_text(0,'失败')
        self.assertTrue(wait_for(lambda:self.bridge.slots[0]['status']=='error'))
        self.assertEqual(self.bridge.slots[0]['error'],'fake failure')

    def test_approval_expiry_and_double_submit(self):
        self.bridge.create(0)
        self.bridge.send_text(0,'审批')
        self.assertTrue(wait_for(lambda:bool(self.bridge.snapshot()['approvals'])))
        self.assertEqual(self.bridge.slots[0]['status'],'approval')
        with self.assertRaises(ValueError):
            self.bridge.decide(0,'500','acceptForSession')
        self.bridge.decide(0,'500','decline')
        with self.assertRaises(ValueError):
            self.bridge.decide(0,'500','accept')
        self.assertTrue(wait_for(lambda:self.bridge.slots[0]['status']=='complete'))

    def test_reject_send_while_approval(self):
        self.bridge.create(0)
        self.bridge.send_text(0,'审批')
        self.assertTrue(wait_for(lambda:bool(self.bridge.snapshot()['approvals'])))
        with self.assertRaises(ValueError):
            self.bridge.send_text(0,'另一条')

    def test_file_or_missing_command_cannot_be_approved(self):
        self.bridge.create(0)
        self.bridge._handle({'id':801,'method':'item/fileChange/requestApproval',
            'params':{'threadId':'test-thread-1','turnId':'t','itemId':'f'}})
        with self.assertRaises(ValueError):
            self.bridge.decide(0,'801','accept')
        self.bridge.decide(0,'801','decline')
        self.bridge._handle({'id':802,'method':'item/commandExecution/requestApproval',
            'params':{'threadId':'test-thread-1','turnId':'t','itemId':'cmd-nopreview'}})
        with self.assertRaises(ValueError):
            self.bridge.decide(0,'802','accept')
        self.bridge.decide(0,'802','decline')

    def test_disconnect_clears_pending_and_blocks_approval(self):
        self.bridge.create(0)
        self.bridge.send_text(0,'审批')
        self.assertTrue(wait_for(lambda:bool(self.bridge.snapshot()['approvals'])))
        self.bridge.proc.terminate()
        self.assertTrue(wait_for(lambda:not self.bridge.snapshot()['connected']))
        self.assertEqual(self.bridge.slots[0]['status'],'disconnected')
        self.assertEqual(self.bridge.snapshot()['approvals'],[])
        with self.assertRaises(ValueError):self.bridge.decide(0,'500','accept')

class TestHTTP(unittest.TestCase):
    def setUp(self):
        self.bridge=Bridge()
        self.bridge.start([sys.executable,FAKE])
        Handler=type('TestHandler',(DashboardHandler,),{'bridge':self.bridge,'token':'temporary-test-key'})
        self.http=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.url='http://127.0.0.1:'+str(self.http.server_port)
        self.t=threading.Thread(target=self.http.serve_forever,daemon=True)
        self.t.start()

    def tearDown(self):
        self.http.shutdown()
        self.http.server_close()
        self.bridge.close()

    def request(self,path,method='GET',body=None,auth=True):
        headers={'Content-Type':'application/json'}
        if auth:headers['Authorization']='Bearer temporary-test-key'
        req=Request(self.url+path,data=json.dumps(body).encode() if body is not None else None,headers=headers,method=method)
        try:
            with urlopen(req,timeout=3) as resp:return resp.status,json.load(resp)
        except Exception as exc:
            if getattr(exc,'code',None):return exc.code,json.loads(exc.read().decode())
            raise

    def test_requires_token(self):
        status,_=self.request('/api/state',auth=False)
        self.assertEqual(status,401)
        status,_=self.request('/api/create','POST',{'slot':0},auth=False)
        self.assertEqual(status,401)

    def test_static_serving_and_csp(self):
        with urlopen(self.url+'/') as response:
            self.assertEqual(response.status,200)
            self.assertIn('小茶灵',response.read().decode())
            self.assertIn('Content-Security-Policy',response.headers)

    def test_create_send_state(self):
        status,resp=self.request('/api/create','POST',{'slot':0})
        self.assertEqual(status,200)
        status,resp=self.request('/api/send','POST',{'slot':0,'text':'测试消息','revision':0})
        self.assertEqual(status,200)
        self.assertTrue(wait_for(lambda:self.bridge.slots[0]['status']=='complete'))
        status,resp=self.request('/api/state')
        self.assertEqual(resp['slots'][0]['status'],'complete')

    def test_invalid_inputs(self):
        self.assertEqual(self.request('/api/create','POST',{'slot':True})[0],400)
        self.assertEqual(self.request('/api/create','POST',{'slot':6})[0],400)
        self.assertEqual(self.request('/api/send','POST',{'slot':0,'text':''})[0],400)
        self.assertEqual(self.request('/api/decide','POST',{'slot':0,'requestId':'1','decision':'acceptForSession'})[0],400)

if __name__=='__main__':unittest.main()
