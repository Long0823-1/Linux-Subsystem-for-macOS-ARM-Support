#!/usr/bin/env python3
import json,os,struct,sys,uuid
from PIL import Image
src=sys.argv[1];out=sys.argv[2]
os.makedirs(out,exist_ok=True)
meta=json.load(open(os.path.join(src,'meta.json')))
valid={16:(0,16),18:(17,18),24:(19,24),32:(25,32),128:(33,128),256:(129,256),512:(257,1.7976931348623157e308)}
desc={(0,1):'D2EB4B7A-1417-3A4A-A4E0-A68C5EE018EC',(0,2):'658A1966-93E7-3384-B205-9C02FC2329D4',(1,1):'0E9F1465-D40D-34F0-9E65-ACE20C6F10F7',(1,2):'153442CF-E122-388E-8184-D109DEE67BBE'}
minimal={1:'B1F40BA3-44EB-394D-9A78-D2443C88F0ED',2:'46160FAA-75DD-3348-A1E1-81ACF55A94EF'}
structs=[];units_total=0
for idx,app in enumerate(meta):
 if 'error' in app: print('skip',app);continue
 digest=app['digest'];db=app['lsUUID'];seq=int(app['seq'])
 rsc=str(uuid.uuid3(uuid.NAMESPACE_URL,digest+'-rsc')).upper()
 units={}
 for u in app['units']:
  size,scale=u['size'],u['scale']
  im=Image.open(os.path.join(src,str(idx),u['file'])).convert('RGBA');px=im.tobytes()
  ba=bytearray(len(px))
  for i in range(0,len(px),4):
   r,g,b,a=px[i],px[i+1],px[i+2],px[i+3]
   ba[i]=r*a//255;ba[i+1]=g*a//255;ba[i+2]=b*a//255;ba[i+3]=a
  unit_uuid=str(uuid.uuid3(uuid.NAMESPACE_URL,f"{digest}-{size}-{scale}")).upper()
  units[(size,scale)]=unit_uuid;vf,vt=valid[size]
  hdr=struct.pack('<IIIIffffffIf',9,len(ba),0,scale,float(size),float(size),float(vf),float(vf),float(size),float(size),0x00200000,1.0)
  with open(os.path.join(out,unit_uuid+'.isdata'),'wb') as f:f.write(hdr);f.write(ba)
  units_total+=1
 for size in [16,18,24,32,128,256,512]:
  for scale in [1,2]:
   unit_uuid=units.get((size,scale),units[(512,2)])
   for bg in [0,1]:
    vf,vt=valid[size];s=bytearray(136)
    s[0:16]=uuid.UUID(digest).bytes
    struct.pack_into('<d',s,16,float(vf));struct.pack_into('<d',s,24,float(vt));struct.pack_into('<d',s,32,float(size))
    struct.pack_into('<I',s,40,scale)
    s[44:60]=uuid.UUID(desc[(bg,scale)]).bytes;s[60:76]=uuid.UUID(unit_uuid).bytes;s[76:92]=uuid.UUID(db).bytes
    struct.pack_into('<Q',s,92,seq);s[100:116]=uuid.UUID(rsc).bytes;s[116]=1;s[117:133]=uuid.UUID(minimal[scale]).bytes
    structs.append(bytes(s))
 print(idx,app['path'],'ok')
open(os.path.join(out,'structs.bin'),'wb').write(b''.join(structs))
print('units',units_total,'structs',len(structs))
