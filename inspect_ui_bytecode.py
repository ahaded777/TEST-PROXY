"""Read-only Luau constant/prototype inspection; never executes bytecode."""
import json
import struct
from pathlib import Path

b=Path('diagnostics/native-ui/main-script.bin').read_bytes()
p=10
def u8():
    global p
    v=b[p];p+=1;return v
def var():
    v=0;s=0
    while True:
        x=u8();v|=(x&127)<<s
        if x<128:return v
        s+=7
def read(n):
    global p
    v=b[p:p+n];p+=n;return v
strings=[]
for _ in range(var()):strings.append(read(var()).decode('utf8',errors='replace'))
def string():
    i=var();return strings[i-1] if i else None
while u8():var()
count=var();protos=[]
for index in range(count):
    size=var();start=p;end=start+size
    stack,params,ups,variadic,flags=read(5)
    read(var())
    n=var();code=list(struct.unpack('<'+'I'*n,read(4*n)))
    constants=[]
    try:
        for _ in range(var()):
            kind=u8()
            if kind==0:v=None
            elif kind==1:v=bool(u8())
            elif kind==2:v=struct.unpack('<d',read(8))[0]
            elif kind==3:v=string()
            elif kind==4:v={'import':struct.unpack('<I',read(4))[0]}
            elif kind==5:v={'table':[var() for _ in range(var())]}
            elif kind==6:v={'closure':var()}
            elif kind==7:v={'vector':list(struct.unpack('<4f',read(16)))}
            elif kind==8:v={'tablevalues':[(var(),struct.unpack('<i',read(4))[0]) for _ in range(var())]}
            elif kind==11:v={'vector':list(struct.unpack('<4d',read(32)))}
            else:raise ValueError(kind)
            constants.append(v)
        children=[var() for _ in range(var())]
        line=var();name=string()
        protos.append({'id':index,'offset':start,'size':size,'stack':stack,'params':params,'ups':ups,
            'code':code,'constants':constants,'children':children,'line':line,'name':name})
    except ValueError:
        protos.append({'id':index,'offset':start,'size':size,'constants':constants})
    p=end
Path('diagnostics/native-ui/protos.json').write_text(json.dumps(protos),encoding='utf8')
for proto in protos:
    if any(isinstance(c,str) and c in ('parseResponseToMetadata','Invalid sdui config','isValidPromptEntry','modals-api/v1/modal') for c in proto['constants']):
        print(json.dumps({k:v for k,v in proto.items() if k!='code'}))
print('Parsed prototypes:',len(protos))
