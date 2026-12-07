import json, tempfile, unittest, zipfile
from pathlib import Path
from analyzer import Archive, attachments, category, record_rows, row_summary, clean_text, normalized

class ArchiveTests(unittest.TestCase):
    def test_multi_zip(self):
        with tempfile.TemporaryDirectory() as td:
            a,b=Path(td)/'a.zip',Path(td)/'b.zip'; base='your_instagram_activity/messages/inbox/demo_123'; conn='connections/followers_and_following'
            def user(n): return {'string_list_data':[{'value':n}]}
            with zipfile.ZipFile(a,'w') as z:
                z.writestr(conn+'/followers_1.json',json.dumps([user('alice')])); z.writestr(conn+'/following.json',json.dumps({'relationships_following':[user('alice'),user('bob')]})); z.writestr(base+'/message_1.json',json.dumps({'title':'Demo','participants':[{'name':'Sample User'}],'messages':[{'sender_name':'Sample User','timestamp_ms':1700000000000,'content':'Ahoj','photos':[{'uri':base+'/photos/1.jpg'}]}]})); z.writestr('../evil.txt','bad')
            with zipfile.ZipFile(b,'w') as z:
                z.writestr(conn+'/followers_2.json',json.dumps([user('eva')])); z.writestr(base+'/photos/1.jpg',b'fake photo'); z.writestr(base+'/message_2.json',json.dumps({'messages':[{'sender_name':'Demo','timestamp_ms':1600000000000,'content':'Olá'}]}))
            ar=Archive([a,b]); self.assertEqual(ar.unsafe,1); self.assertEqual(ar.followers()['followers'],{'alice','eva'}); self.assertEqual(ar.followers()['following'],{'alice','bob'}); rows,people,title,errors=ar.messages(ar.chats()[base]); self.assertEqual(len(rows),2); self.assertEqual(rows[0][0]['content'],'Olá'); self.assertEqual(attachments(*[rows[1][0],ar,rows[1][1]]),[base+'/photos/1.jpg']); self.assertEqual(errors,[]); ar.close()
    def test_generic(self):
        obj={'comments':[{'string_map_data':{'Comment':{'value':'Čau','timestamp':1700000000}}}]}; rows=record_rows(obj); self.assertIn('Čau',row_summary(rows[0])[1]); self.assertTrue(row_summary(rows[0])[0]); self.assertEqual(category('your_instagram_activity/comments/post_comments.json'),'Comments'); self.assertEqual(clean_text('OlÃ¡'),'Olá'); self.assertIsNone(normalized('../bad'))
    def test_duplicate_followers(self):
        with tempfile.TemporaryDirectory() as td:
            paths=[Path(td)/f'{i}.zip' for i in range(2)]
            for p in paths:
                with zipfile.ZipFile(p,'w') as z: z.writestr('followers_1.json','[]'); z.writestr('following.json','{"relationships_following":[]}')
            ar=Archive(paths)
            with self.assertRaises(ValueError): ar.followers()
            ar.close()
if __name__=='__main__': unittest.main()
