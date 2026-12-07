import json, tempfile, unittest, zipfile
from pathlib import Path
from tracker import read_export, compute, snapshot, save_history, load_history, parse_json, parse_html

def entries(*users):
    return [{'title':'','string_list_data':[{'value':u,'href':'https://www.instagram.com/'+u}]} for u in users]

class Tests(unittest.TestCase):
    def test_zip_and_history(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'export.zip'
            with zipfile.ZipFile(p,'w') as z:
                z.writestr('connections/followers_and_following/followers_1.json',json.dumps(entries('Alice','bob')))
                z.writestr('connections/followers_and_following/followers_2.json',json.dumps(entries('carol','alice')))
                z.writestr('connections/followers_and_following/following.json',json.dumps({'relationships_following':[{'title':'alice','string_list_data':[{'href':'https://www.instagram.com/_u/alice'}]}, *entries('dave')]}))
                z.writestr('messages/inbox/private.json','not a valid JSON')
            data=read_export(p)
            self.assertEqual(data,{'followers':{'alice','bob','carol'},'following':{'alice','dave'}})
            a=snapshot(data); b=snapshot({'followers':{'alice','carol','eve'},'following':{'alice','dave'}})
            r=compute(b,a)
            for k,v in {'not_back':{'dave'},'not_you':{'carol','eve'},'mutual':{'alice'},'lost':{'bob'},'new':{'eve'}}.items(): self.assertEqual(r[k],v)
            self.assertIsNone(compute(a)['lost'])
            hist=Path(d)/'history.json'; save_history([a,b],hist); self.assertEqual(load_history(hist),[a,b])
    def test_folder(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); (p/'followers_1.json').write_text('[]'); (p/'following.json').write_text('{"relationships_following":[]}')
            self.assertEqual(read_export(p),{'followers':set(),'following':set()})
            (p/'followers_3.json').write_text('[]')
            with self.assertRaises(ValueError): read_export(p)
    def test_missing(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); (p/'following.json').write_text('[]')
            with self.assertRaises(ValueError): read_export(p)
    def test_html(self):
        self.assertEqual(parse_html(b'<a href="https://www.instagram.com/_u/Abc">Abc</a><a href="https://www.instagram.com/accounts/">x</a>','following'),{'abc'})
    def test_malformed(self):
        with self.assertRaises(ValueError): parse_json(b'[{"title":""}]','followers')

if __name__=='__main__': unittest.main()
