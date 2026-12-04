"""Real HTTP authorization and CRUD for the end-to-end voice config; secrets never echoed."""
import asyncio
import tempfile
import unittest
from pathlib import Path

from tests.test_http import Auth, FakeRobotd, FIXTURE, Log, PW, Robotd, WEB, build_app, uvicorn
from tests.test_models_http import request_raw


class VoiceRealtimeHttp(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = Log(Path(self.tmp.name)/'logs', echo=False, background=False)
        self.auth = Auth(Path(self.tmp.name)/'state', self.log)
        self.auth.set_password(PW)
        self.fake = FakeRobotd(FIXTURE)
        self.fake_server, port = await self.fake.serve_tcp()
        self.rd = Robotd(f'tcp:127.0.0.1:{port}', f'tcp:127.0.0.1:{port}', self.log)
        app = build_app(auth=self.auth, robotd=self.rd, log=self.log, web_dir=WEB,
                        duck={'label':'测试鸭'}, state_dir=self.tmp.name)
        self.server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=0, ws='wsproto',
            http='h11', lifespan='on', log_level='critical'))
        self.task = asyncio.create_task(self.server.serve())
        while not self.server.started:
            await asyncio.sleep(.01)
        self.port = self.server.servers[0].sockets[0].getsockname()[1]
        self.origin = f'http://127.0.0.1:{self.port}'
        _, headers, _ = await self.call('POST','/api/login',{'password':PW},{'Origin':self.origin})
        self.headers = {'Cookie':headers['set-cookie'].split(';')[0], 'Origin':self.origin}
        _,_,session = await self.call('GET','/api/session',headers=self.headers)
        self.headers['X-CSRF'] = session['csrf']

    async def asyncTearDown(self):
        self.server.should_exit = True
        await self.task
        self.fake_server.close()
        await self.fake_server.wait_closed()
        self.tmp.cleanup()

    async def call(self,*args,**kwargs):
        return await asyncio.to_thread(request_raw,self.port,*args,**kwargs)

    async def save(self,**fields):
        _,_,payload = await self.call('POST','/api/voice-realtime',{'op':'save','connection':{
            'name':'test','provider':'qwen_omni_realtime',
            'base_url':'wss://dashscope.aliyuncs.com/api-ws/v1/realtime',
            'model':'qwen3.8-omni-flash-realtime','auth_mode':'bearer','api_key':'test-private-key',**fields}},self.headers)
        return payload

    async def test_authorization_csrf_origin_password_and_no_store(self):
        for method in ('GET','POST'):
            status,headers,_ = await self.call(method,'/api/voice-realtime',{'op':'select','id':None} if method=='POST' else None)
            self.assertEqual(status,401)
            self.assertEqual(headers['cache-control'],'no-store')
        for headers in ({**self.headers,'Origin':'http://evil.example'},
                        {k:v for k,v in self.headers.items() if k != 'X-CSRF'}):
            status,_,_ = await self.call('POST','/api/voice-realtime',{'op':'select','id':None},headers)
            self.assertEqual(status,403)
        self.auth.clear_password()
        status,_,data = await self.call('GET','/api/voice-realtime',headers=self.headers)
        self.assertEqual(status,403)
        self.assertEqual(data['code'],'password_required')

    async def test_crud_and_secret_never_echoed(self):
        payload = await self.save(system_prompt='你是无限光河的鸭子。', wake_word='光河')
        self.assertTrue(payload['ok'])
        ident = payload['saved_id']
        self.assertNotIn('test-private-key', str(payload))
        conn = payload['connections'][0]
        self.assertTrue(conn['key_configured'])
        self.assertTrue(conn['ready'])
        self.assertEqual(conn['wake_word'],'光河')
        self.assertEqual(conn['mode'],'vad')
        _,_,selected = await self.call('POST','/api/voice-realtime',{'op':'select','id':ident},self.headers)
        self.assertEqual(selected['current_id'],ident)
        _,_,deleted = await self.call('POST','/api/voice-realtime',{'op':'delete','id':ident},self.headers)
        self.assertIsNone(deleted['current_id'])
        self.assertEqual(deleted['connections'],[])

    async def test_bad_op_and_url_refused(self):
        _,_,bad = await self.call('POST','/api/voice-realtime',{'op':'chat'},self.headers)
        self.assertFalse(bad['ok'])
        _,_,badurl = await self.call('POST','/api/voice-realtime',{'op':'save','connection':{
            'name':'x','provider':'qwen_omni_realtime','base_url':'https://example.com',
            'model':'m','auth_mode':'bearer'}},self.headers)
        self.assertFalse(badurl['ok'])
        self.assertEqual(badurl['code'],'validation')


if __name__ == '__main__':
    unittest.main()
