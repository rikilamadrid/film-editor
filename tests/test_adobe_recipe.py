import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import adobe_recipe as R


class StyleContract(unittest.TestCase):
    def test_motion_kit_palette_and_font_reach_native_recipe(self):
        style={'palette':{'ink':'#EFEFEF','accent':'#DD4400','ground':'#112233'},
               'type':{'display':{'font':'Helvetica-Bold'}}}
        with tempfile.TemporaryDirectory() as d:
            R.prepare('after-effects','kinetic_type',style,{},Path(d)/'ae',d)
            request=json.loads((Path(d)/'ae/request.json').read_text())
            self.assertEqual(request['style'],{'foreground':'#EFEFEF','accent':'#DD4400','font':'Helvetica-Bold'})
            R.prepare('photoshop','editorial_cover',style,{},Path(d)/'ps',d)
            spec=json.loads((Path(d)/'ps/package.json').read_text())['content']
            self.assertEqual((spec['background'],spec['ink'],spec['accent'],spec['font']),
                             ('112233','EFEFEF','DD4400','Helvetica-Bold'))


if __name__=='__main__':unittest.main()
