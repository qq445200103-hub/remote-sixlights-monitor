"""Exercise the normal HTTP handler with memory streams, independent of socket permissions."""
import io
import json
import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from bridge import Bridge
from server import DashboardHandler, LocalPairing, SixLightsServer

class Transport:
    def __init__(self, request):
        self.input = io.BytesIO(request)
        self.output = bytearray()
    def makefile(self, *args):
        return self.input
    def sendall(self, body):
        self.output.extend(body)

class OfflineHTTP(unittest.TestCase):
    def setUp(self):
        self.bridge = Bridge()
        self.bridge.start([sys.executable, str(pathlib.Path(__file__).with_name('fake_codex.py'))])
        self.addCleanup(self.bridge.close)
        self.pairing = LocalPairing()
        self.handler = type('Handler', (DashboardHandler,), {'bridge': self.bridge, 'token': 'fixture', 'pairing': self.pairing})
    def request(self, path, body=None, auth=True, host='127.0.0.1'):
        data = json.dumps(body).encode() if body is not None else b''
        head = [('POST' if body is not None else 'GET') + ' ' + path + ' HTTP/1.0', 'Host: localhost',
                'Content-Length: ' + str(len(data))]
        if auth:
            head.append('Authorization: Bearer fixture')
        transport = Transport(('\r\n'.join(head)+'\r\n\r\n').encode()+data)
        self.handler(transport, (host, 1234), SimpleNamespace(server_address=(host, 8877)))
        header, payload = bytes(transport.output).split(b'\r\n\r\n',1)
        return int(header.split()[1]), payload
    def test_access_and_static(self):
        self.assertEqual(self.request('/api/state',auth=False)[0],401)
        self.assertEqual(self.request('/api/decide',{},auth=False)[0],401)
        self.assertIn('小茶灵'.encode(),self.request('/')[1])
        self.assertEqual(len(json.loads(self.request('/api/state')[1])['slots']),6)
    def test_pair_once_locally(self):
        ticket=self.pairing.issue()
        self.assertEqual(self.request('/api/pair',{'ticket':ticket},False,'198.51.100.20')[0],403)
        self.assertEqual(self.request('/api/pair',{'ticket':ticket},False)[0],200)
        self.assertEqual(self.request('/api/pair',{'ticket':ticket},False)[0],401)
    def test_pair_expiry(self):
        ticket=self.pairing.issue()
        with patch('server.time.monotonic',return_value=self.pairing.expires+1):
            self.assertFalse(self.pairing.consume(ticket))
    def test_duplicate_after_completion(self):
        self.assertEqual(self.request('/api/create',{'slot':0})[0],200)
        content={'slot':0,'revision':0,'text':'测试'}
        self.assertEqual(self.request('/api/send',content)[0],200)
        self.assertEqual(self.request('/api/send',content)[0],400)
        self.assertEqual(self.request('/api/create',{'slot':0})[0],400)
    def test_unknown_terminal_and_stale_approval(self):
        self.bridge.create(0)
        call={'id':81,'method':'item/commandExecution/requestApproval','params':{'threadId':'test-thread-1','turnId':'t','command':'echo hello'}}
        self.bridge._handle(call)
        self.bridge._handle({'method':'turn/completed','params':{'threadId':'test-thread-1','turn':{'id':'t','status':'futureUnknown'}}})
        self.assertEqual(self.bridge.slots[0]['status'],'unknown')
        self.assertFalse(self.bridge.snapshot()['approvals'])
        self.assertEqual(self.request('/api/decide',{'slot':0,'requestId':'81','decision':'accept'})[0],400)
    def test_exclusive_listener(self):
        with SixLightsServer(('127.0.0.1',0),self.handler) as first:
            with self.assertRaises(OSError):
                SixLightsServer(first.server_address,self.handler)
