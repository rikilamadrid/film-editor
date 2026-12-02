#!/usr/bin/env python3
"""Prepare tiny, entirely synthetic Adobe demonstration packages. Never launches apps."""
import argparse
import json
import math
from pathlib import Path
import struct
import zlib
from adobe_common import storage_check
import adobe_ae
import adobe_ps
import adobe_ps_collage


def landscape(path):
    w,h=960,720
    rows=[]
    for y in range(h):
        row=bytearray()
        for x in range(w):
            t=y/h
            if y>h*.64+60*math.sin(x/210): rgb=(30+int(x/w*12),58+int(x/w*8),67)
            elif y>h*.47+50*math.sin(x/180+1):rgb=(69,101,110)
            else:rgb=(int(236-75*t),int(175+15*t),int(123+50*t))
            if (x-w*.72)**2+(y-h*.25)**2 < 64**2:rgb=(247,221,167)
            row.extend(rgb)
        rows.append(b'\0'+row)
    def chunk(k,d):return struct.pack('>I',len(d))+k+d+struct.pack('>I',zlib.crc32(k+d)&0xffffffff)
    Path(path).write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,2,0,0,0))+
                          chunk(b'IDAT',zlib.compress(b''.join(rows)))+chunk(b'IEND',b''))


def prepare(out):
    out=Path(out).resolve()
    storage_check(out)
    out.mkdir(parents=True,exist_ok=False)
    landscape(out/'synthetic-landscape.png')
    adobe_ps.build({},out/'cover_v01',out)
    adobe_ps_collage.build(out/'synthetic-landscape.png',out/'collage_v01',out)
    for recipe in adobe_ae.RECIPES:
        adobe_ae.build(recipe,out/(recipe+'_v01'),project=out)
    report={'kind':'splice87/adobe-synthetic-demo','scope':'prepared only; no native documents or renders yet',
            'source':'procedural geometric landscape; no photos or personal media',
            'packages':['cover_v01','collage_v01']+[r+'_v01' for r in adobe_ae.RECIPES]}
    (out/'demo.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',required=True)
    a=p.parse_args()
    try:print(json.dumps(prepare(a.out),indent=2))
    except (OSError,ValueError,RuntimeError) as e:p.exit(2,str(e)+'\n')


if __name__=='__main__':main()
