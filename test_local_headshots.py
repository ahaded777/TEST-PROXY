import json
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from hpack import Encoder,Decoder
from PIL import Image
import numpy as np
import local_headshots as portraits
from local_inventory import LocalInventory
from session_currency_proxy import HTTP1,HTTP2,frame
from test_session_purchase_mock import frames


class LocalHeadshotTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.patch=patch.object(portraits,'ROOT',self.root);self.patch.start();self.addCleanup(self.patch.stop)
        (self.root/'local-headshots.json').write_text('{"enabled":true}')
        self.inv=LocalInventory(self.root/'inventory.json')
        self.model={'assets':[{'id':123,'assetType':{'id':79}}]}
        self.inv.data.update(activeUserId=42,localAvatars={'42':self.model})
        self.key=portraits.fingerprint(self.model)
        self.path=self.root/f'headshot-render/portraits/42-{self.key}.png'
        self.path.parent.mkdir(parents=True);Image.new('RGBA',(8,8),'red').save(self.path)
        self.target=f'/xmodz-local-headshots/42/{self.key}.png'
        self.session=SimpleNamespace(inventory=self.inv,edit=True,simulate_purchases=True,
            capture_purchases=False,capture_avatar_assets=False,host='thumbnails.roblox.com',output=self.root,balance=100)

    def test_only_own_headshot_changes_and_missing_render_preserves_original(self):
        body={'data':[{'targetId':42,'requestId':'type=AvatarHeadShot&id=42','imageUrl':'original'},
            {'targetId':42,'requestId':'type=Avatar&id=42','imageUrl':'body'},
            {'targetId':99,'requestId':'type=AvatarHeadShot&id=99','imageUrl':'other'}]}
        result=self.inv.merge('thumbnails.roblox.com','/v1/batch',body)
        self.assertTrue(result['data'][0]['imageUrl'].endswith(self.target))
        self.assertEqual(result['data'][1:],body['data'][1:])
        self.assertEqual(body['data'][0]['imageUrl'],'original')
        self.inv.data['localAvatars']['42']['assets'][0]['id']=456
        self.assertIs(self.inv.merge('thumbnails.roblox.com','/v1/batch',body),body)
        self.assertIsNone(portraits.image_payload(self.inv,'thumbnails.roblox.com',self.target))

    def test_http1_serves_rendered_png_instead_of_json_or_upstream_error(self):
        http=HTTP1(self.session)
        http.feed(f'GET {self.target} HTTP/1.1\r\nHost: thumbnails.roblox.com\r\n\r\n'.encode(),True)
        response=http.feed(b'HTTP/1.1 404 Not Found\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{}',False)
        headers,body=response.split(b'\r\n\r\n',1)
        self.assertIn(b'200',headers.split(b'\r\n')[0]);self.assertIn(b'image/png',headers)
        self.assertEqual(body,self.path.read_bytes())

    def test_previous_url_serves_new_selection_and_save_wakes_renderer(self):
        portraits._wake.clear()
        self.inv.data['localAvatars']['42']['assets'][0]['id']=456
        self.inv.save()
        self.assertTrue(portraits._wake.is_set())
        self.addCleanup(portraits._wake.clear)
        # A cached URL must not return the old red portrait while inputs load.
        self.assertIsNone(portraits.image_payload(self.inv,'thumbnails.roblox.com',self.target))
        current=self.path.parent/f'42-{portraits.fingerprint(self.model)}.png'
        Image.new('RGBA',(8,8),'blue').save(current)
        self.assertEqual(portraits.image_payload(self.inv,'thumbnails.roblox.com',self.target),current.read_bytes())
        self.assertNotEqual(current.read_bytes(),self.path.read_bytes())
        self.inv.data['activeUserId']=99
        self.assertIsNone(portraits.image_payload(self.inv,'thumbnails.roblox.com',self.target))

    def test_v5_neutral_mesh_skips_extended_header_and_skinning(self):
        path=self.root/'head.mesh'
        header=struct.pack('<HHIIHHIHBBII',32,0,3,1,2,1,0,0,1,0,1,4)
        vertices=b''.join(struct.pack('<8f8B',*point,0,0,-1,*uv,*([0]*8))
            for point,uv in [((0,0,0),(0,0)),((1,0,0),(1,0)),((0,1,0),(0,1))])
        path.write_bytes(b'version 5.00\n'+header+vertices+bytes(24)+struct.pack('<5I',0,1,2,0,1)+b'FACS')
        points,faces,uv=portraits.mesh(path)
        self.assertEqual(points.tolist(),[[0,0,0],[1,0,0],[0,1,0]])
        self.assertEqual(faces.tolist(),[[0,1,2]])
        self.assertEqual(uv.tolist(),[[0,0],[1,0],[0,1]])

    def test_legacy_mesh_stride_and_lod_select_correct_geometry(self):
        for version,stride in ((2,36),(2,40),(3,36),(3,40)):
            with self.subTest(version=version,stride=stride):
                path=self.root/'legacy.mesh'
                header=(struct.pack('<HBBII',12,stride,12,3,1) if version==2 else
                        struct.pack('<HBBHHII',16,stride,12,4,3,3,2))
                vertices=b''.join(struct.pack('<8f',*point,0,0,-1,*uv)+bytes(stride-32)
                    for point,uv in [((0,0,0),(0,0)),((1,0,0),(1,0)),((0,1,0),(0,1))])
                tail=struct.pack('<3I',0,1,2) if version==2 else struct.pack('<9I',0,1,2,2,1,0,0,1,2)
                path.write_bytes(f'version {version}.00\n'.encode()+header+vertices+tail)
                points,faces,uv=portraits.mesh(path)
                self.assertEqual(faces.tolist(),[[0,1,2]])
                self.assertEqual(points[1].tolist(),[1,0,0])
                self.assertEqual(uv[2].tolist(),[0,1])

    def test_text_mesh_scale_and_inverted_uv(self):
        path=self.root/'text.mesh'
        triangle=b'[0,0,0][0,0,-1][0,1,0][2,0,0][0,0,-1][1,1,0][0,2,0][0,0,-1][0,0,0]'
        for version,extent in (('1.00',1),('1.01',2)):
            path.write_bytes(f'version {version}\n1\n'.encode()+triangle)
            points,faces,uv=portraits.mesh(path)
            self.assertEqual(points[1].tolist(),[extent,0,0])
            self.assertEqual(faces.tolist(),[[0,1,2]])
            self.assertEqual(uv.tolist(),[[0,0],[1,0],[0,1]])
        path.write_bytes(b'version 1.00\n2\n'+triangle)
        with self.assertRaises(ValueError):portraits.mesh(path)

    def test_captured_head_anchor_rotations_are_preserved(self):
        rotation=[0,-1,0,1,0,0,0,0,1]
        instances=[{'class':'Vector3Value','properties':{'Name':'HairAttachment','Value':[0,1,0]}},
            {'class':'Attachment','properties':{'Name':'HatAttachment','CFrame':{'position':[1,2,3],'rotation':rotation}}},
            {'class':'CFrameValue','properties':{'Name':'FaceFrontAttachment','Value':{'position':[0,0,-1],'rotation':rotation}}}]
        anchors=portraits.head_anchors(instances)
        self.assertTrue(np.array_equal(anchors['HairAttachment'][1],np.eye(3)))
        position,orientation=anchors['HatAttachment']
        self.assertTrue(np.array_equal(np.array([1,0,0])@orientation.T+position,[1,3,3]))
        self.assertTrue(np.array_equal(anchors['FaceFrontAttachment'][0],[0,0,-1]))

    def test_real_separate_renderer_produces_png_from_cached_geometry(self):
        models=self.root/'avatar-models';models.mkdir()
        resources=self.root/'headshot-render/resources';resources.mkdir(parents=True)
        (models/'123.rbxm').write_text('<roblox version="4"><Item class="SpecialMesh"><Properties>'
            '<Content name="MeshId"><url>rbxassetid://801</url></Content>'
            '<Content name="TextureId"><url>rbxassetid://901</url></Content>'
            '</Properties></Item></roblox>')
        (resources/'801.bin').write_bytes(b'version 1.01\n1\n'
            b'[-1,-1,0][0,0,-1][0,1,0][1,-1,0][0,0,-1][1,1,0][0,1,0][0,0,-1][0.5,0,0]')
        Image.new('RGBA',(2,2),'white').save(resources/'901.bin',format='PNG')
        self.path.unlink()
        result=portraits.render_offline(self.model,self.path)
        self.assertEqual(result['pieces'],1)
        self.assertGreater(result['visible_pixels'],0)
        with Image.open(self.path) as image:
            self.assertEqual(image.size,(420,420))
            alpha=np.asarray(image)[...,3].copy()
        self.assertGreater(int(np.count_nonzero((alpha>0)&(alpha<255))),0)

    def test_zstd_ktx2_client_texture_decodes_and_rejects_truncation(self):
        import zstandard
        # One four-by-four opaque red BC1 block, stored as KTX2 level zero.
        raw=struct.pack('<HHI',0xf800,0,0)
        packed=zstandard.ZstdCompressor().compress(raw)
        header=b'\xabKTX 20\xbb\r\n\x1a\n'+struct.pack('<9I',131,1,4,4,0,0,1,1,2)+bytes(32)
        payload=header+struct.pack('<3Q',104,len(packed),len(raw))+packed
        path=self.root/'client.ktx2';path.write_bytes(payload)
        pixels=portraits.texture(path)
        self.assertEqual(pixels.shape,(4,4,4))
        self.assertTrue(np.all(pixels==[255,0,0,255]))
        path.write_bytes(payload[:-1])
        with self.assertRaises(ValueError):portraits.texture(path)

    def test_neck_accessory_uses_torso_joint_in_head_coordinates(self):
        image=self.root/'headshot-render/resources/901.bin'
        image.parent.mkdir(parents=True,exist_ok=True)
        Image.new('RGBA',(2,2),'white').save(image,format='PNG')
        identity=[1,0,0,0,1,0,0,0,1]
        def anchor(name,y):return {'class':'Attachment','properties':{
            'Name':name,'CFrame':{'position':[0,y,0],'rotation':identity}}}
        def geometry(mid):return {'class':'SpecialMesh','properties':{
            'MeshId':'rbxassetid://'+str(mid),'TextureId':'rbxassetid://901'}}
        head=[anchor('NeckRigAttachment',-.5),geometry(801)]
        torso=[anchor('NeckRigAttachment',1),anchor('NeckAttachment',.8)]
        neck=[anchor('NeckAttachment',.1),geometry(802)]
        model={'assets':[{'id':3,'assetType':{'id':43}},
            {'id':1,'assetType':{'id':17}},{'id':2,'assetType':{'id':27}}]}
        vertices=np.array([[0,0,0],[1,0,0],[0,1,0]],dtype=float)
        faces=np.array([[0,1,2]],dtype=np.uint32);uv=np.array([[0,0],[1,0],[0,1]],dtype=float)
        with patch.object(portraits,'read_model',side_effect=lambda p:{'1.rbxm':head,'2.rbxm':torso,'3.rbxm':neck}[p.name]), \
             patch.object(portraits,'mesh',return_value=(vertices,faces,uv)):
            pieces=portraits.scene(model)
        self.assertEqual(len(pieces),2)
        self.assertTrue(np.allclose(pieces[0][0],vertices))
        self.assertTrue(np.allclose(pieces[1][0],vertices+[0,-.8,0]))

    def test_neck_accessory_is_included_when_head_has_matching_anchor(self):
        texture_path=self.root/'headshot-render/resources/901.bin'
        texture_path.parent.mkdir(parents=True,exist_ok=True)
        Image.new('RGBA',(2,2),'white').save(texture_path,format='PNG')
        rotation=[1,0,0,0,1,0,0,0,1]
        head=[{'class':'Attachment','properties':{'Name':'NeckAttachment','CFrame':{
            'position':[0,-0.5,0],'rotation':rotation}}},
            {'class':'SpecialMesh','properties':{'MeshId':'rbxassetid://801',
            'TextureId':'rbxassetid://901'}}]
        collar=[{'class':'Attachment','properties':{'Name':'NeckAttachment','CFrame':{
            'position':[0,0,0],'rotation':rotation}}},
            {'class':'SpecialMesh','properties':{'MeshId':'rbxassetid://802',
            'TextureId':'rbxassetid://901'}}]
        model={'assets':[{'id':123,'assetType':{'id':17}},
                         {'id':456,'assetType':{'id':43}}]}
        vertices=np.array([[0,0,0],[1,0,0],[0,1,0]],dtype=float)
        faces=np.array([[0,1,2]],dtype=np.uint32)
        uv=np.array([[0,0],[1,0],[0,1]],dtype=float)
        with patch.object(portraits,'read_model',side_effect=lambda path: head if '123.rbxm' in str(path) else collar), \
             patch.object(portraits,'mesh',return_value=(vertices,faces,uv)):
            pieces=portraits.scene(model)
        self.assertEqual(len(pieces),2)
        self.assertTrue(np.array_equal(pieces[1][0],vertices+np.array([0,-0.5,0])))

    def test_http2_png_has_correct_headers_length_and_scope(self):
        http=HTTP2(self.session)
        http.feed(HTTP2.PREFACE+frame(1,5,1,Encoder().encode([
            (':method','GET'),(':scheme','https'),(':authority','thumbnails.roblox.com'),(':path',self.target)])),True)
        result=http.feed(frame(1,4,1,Encoder().encode([(':status','404'),('content-type','application/json'),('content-length','2')]))+frame(0,1,1,b'{}'),False)
        parts=frames(result);headers=dict(Decoder().decode(parts[0][3]));body=b''.join(p for kind,flags,stream,p in parts if kind==0)
        self.assertEqual(headers[':status'],'200');self.assertEqual(headers['content-type'],'image/png')
        self.assertEqual(int(headers['content-length']),len(body));self.assertEqual(body,self.path.read_bytes())
        self.inv.data['activeUserId']=99
        self.assertIsNone(portraits.image_payload(self.inv,'thumbnails.roblox.com',self.target))


if __name__=='__main__':unittest.main()
