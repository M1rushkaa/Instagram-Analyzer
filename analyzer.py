"""Instagram Analyzer 2.1.0 — local archive reader; no network client."""
import csv, json, os, re, shutil, subprocess, sys, tempfile, zipfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path, PurePosixPath
from html.parser import HTMLParser
from urllib.parse import urlsplit
import webbrowser
import math
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tracker import Tracker, load_lists, snapshot, save_history, BG, PANEL, CARD, TEXT, MUTED, ACCENT, BORDER, MAX_FILE, clean_user

APP = 'Instagram Analyzer 2.1.0'
IMAGES = {'.jpg','.jpeg','.png','.gif','.webp','.bmp','.tif','.tiff','.heic'}
VIDEOS = {'.mp4','.mov','.webm','.m4v','.avi','.3gp'}
AUDIO = {'.mp3','.m4a','.aac','.wav','.ogg','.opus','.flac','.oga','.amr'}
ISO_MEDIA = {'.mp4','.mov','.m4v','.3gp','.m4a'}
AMBIGUOUS_MEDIA = ISO_MEDIA | {'.webm','.ogg'}
MEDIA = IMAGES | VIDEOS | AUDIO
CHAT_RE = re.compile(r'^message(?:_\d+)?\.json$',re.I)
TEXT_EXT = {'.json','.html','.htm','.txt','.csv','.xml','.log','.md'}
MAX_MEDIA = 1024**3
GROUPS = ['Comments','Likes and reactions','Saved','Search history','Reels and viewed content','Posts and stories','Contacts and accounts','Security','Ads and interests','Profile and settings','Messages - source files','Other']


def iso_media_kind(stream, size):
    """Inspect MP4/MOV track handlers, not file extension or file name.
    Skip sample payloads via seek; read only container metadata.
    """
    def boxes(start, end):
        offset = start
        while offset + 8 <= end:
            stream.seek(offset)
            head = stream.read(8)
            if len(head) != 8: break
            length = int.from_bytes(head[:4], 'big'); typ = head[4:]; header = 8
            if length == 1:
                ext = stream.read(8)
                if len(ext) != 8: break
                length = int.from_bytes(ext, 'big'); header = 16
            elif length == 0: length = end - offset
            if length < header or offset + length > end: break
            yield typ, offset + header, offset + length
            offset += length
    tracks = set()
    for typ, start, end in boxes(0, size):
        if typ != b'moov': continue
        for t, a, b in boxes(start, end):
            if t != b'trak': continue
            for u, c, d in boxes(a, b):
                if u != b'mdia': continue
                for v, e, f in boxes(c, d):
                    if v == b'hdlr' and f-e >= 12:
                        stream.seek(e+8); tracks.add(stream.read(4))
        break
    return 'Videos' if b'vide' in tracks else 'Audio' if b'soun' in tracks else 'Unknown'


def webm_media_kind(stream, size):
    """Read Matroska/WebM track types without decoding samples."""
    def vint(is_id=False):
        first = stream.read(1)
        if not first or first == b'\0': raise ValueError('Bad EBML integer')
        n=1; mask=128
        while not first[0] & mask: n+=1; mask >>= 1
        tail=stream.read(n-1)
        if len(tail)!=n-1: raise ValueError('Truncated EBML integer')
        value=int.from_bytes(first+tail,'big')
        if is_id: return value
        value &= (1 << (7*n))-1
        return None if value==(1 << (7*n))-1 else value
    def elements(start,end):
        offset=start
        while offset<end:
            stream.seek(offset); typ=vint(True); length=vint(); a=stream.tell()
            b=end if length is None else a+length
            if b>end or b<=offset: break
            yield typ,a,b
            offset=b
    tracks=set()
    for typ,a,b in elements(0,size):
        if typ != 0x18538067: continue
        for t,c,d in elements(a,b):
            if t == 0x1F43B675: break  # Clusters normally follow Tracks.
            if t != 0x1654AE6B: continue
            for u,e,f in elements(c,d):
                if u != 0xAE: continue
                for v,g,h in elements(e,f):
                    if v==0x83 and 0<h-g<=8:
                        stream.seek(g); tracks.add(int.from_bytes(stream.read(h-g),'big'))
            break
        break
    return 'Videos' if 1 in tracks else 'Audio' if 2 in tracks else 'Unknown'


def media_kind(name, archive):
    ext=Path(name).suffix.lower()
    if ext in IMAGES: return 'Photos'
    if ext not in MEDIA: return None
    if ext not in AMBIGUOUS_MEDIA: return 'Audio' if ext in AUDIO else 'Videos'
    try:
        with archive.open(name) as stream:
            size=archive.files[name][2]
            if ext in ISO_MEDIA: return iso_media_kind(stream,size)
            if ext=='.webm': return webm_media_kind(stream,size)
            # Ogg can contain either Theora video or audio codecs.
            header=stream.read(min(size,65536))
            if b'\x80theora' in header: return 'Videos'
            if any(sig in header for sig in (b'OpusHead',b'\x01vorbis',b'Speex   ',b'\x7fFLAC')): return 'Audio'
    except (OSError,ValueError,EOFError,RuntimeError,zipfile.BadZipFile): pass
    return 'Unknown'

def clean_text(s):
    if not isinstance(s,str): return s
    if not any(c in s for c in ('Ã','Â','ð','â','Å','Ä','Ð','Ñ','\x80','\x9f')): return s
    try: return s.encode('latin1').decode('utf8')
    except UnicodeError: return s

def fix(obj):
    if isinstance(obj,str): return clean_text(obj)
    if isinstance(obj,list): return [fix(x) for x in obj]
    if isinstance(obj,dict): return {k:fix(v) for k,v in obj.items()}
    return obj

def normalized(name):
    # Never extract paths from archive metadata. Reject unsafe paths outright.
    if not isinstance(name,str): return None
    n=name.replace('\\','/'); p=PurePosixPath(n)
    if not n or p.is_absolute() or '..' in p.parts or ':' in n or '\x00' in n: return None
    return p.as_posix()

def date(ts):
    try:
        t=float(ts); return datetime.fromtimestamp(t/1000 if abs(t)>1e11 else t).strftime('%d.%m.%Y %H:%M')
    except (ValueError,TypeError,OverflowError,OSError): return ''

def timestamp_seconds(value):
    if isinstance(value,bool): return None
    try:
        t=float(value)
        if abs(t)>1e11: t/=1000
        if not math.isfinite(t) or t<=0: return None
        datetime.fromtimestamp(t)
        return t
    except (ValueError,TypeError,OverflowError,OSError): return None

def profile_url(username):
    user=clean_user(username)
    if not user or user in {'p','reel','reels','tv','accounts','direct','explore','stories','_u','about','legal','developer'}: return None
    return 'https://www.instagram.com/'+user+'/'

def post_url(value):
    """Only direct Instagram post/reel links; discard tracking parameters."""
    if not isinstance(value,str): return None
    try:
        u=urlsplit(value.strip())
        if u.scheme not in ('http','https') or u.netloc.lower() not in ('instagram.com','www.instagram.com','m.instagram.com'): return None
        m=re.fullmatch(r'/(p|reel|reels|tv)/([A-Za-z0-9_-]+)/?',u.path)
        if m: return 'https://www.instagram.com/'+('reel' if m[1]=='reels' else m[1])+'/'+m[2]+'/'
    except ValueError: pass
    return None

def activity_actions(record):
    links=[]; owner=None; comment=None
    if not isinstance(record,dict): return links,owner,comment
    fields=record.get('string_map_data',{})
    if isinstance(fields,dict):
        def field(name):
            obj=next((v for k,v in fields.items() if k.casefold()==name),None)
            return obj.get('value') if isinstance(obj,dict) else obj
        owner=clean_user(field('media owner') or field('username') or field('author'))
        comment=field('comment')
    for key,value in flatten(record):
        # Do not mistake a URL typed inside a comment for the commented post.
        if key.lower().split('.')[-1] in ('href','uri','url','link','permalink','media_url','post_url'):
            link=post_url(value)
            if link and link not in links: links.append(link)
    if owner is None and links:
        owner=clean_user(record.get('title')) or clean_user(record.get('username'))
    return links,owner,comment if isinstance(comment,str) else None

def category(name):
    n=name.lower(); b=PurePosixPath(n).name
    if 'messages/' in n: return 'Messages - source files'
    if 'comment' in n and 'like' not in n: return 'Comments'
    if 'like' in n or 'reaction' in n: return 'Likes and reactions'
    if 'saved' in n or 'bookmark' in n: return 'Saved'
    if 'search' in n: return 'Search history'
    if any(x in n for x in ('watched','viewed','seen','reels_you','videos_you','posts_you')) and 'ads' not in n: return 'Reels and viewed content'
    if any(x in n for x in ('login','logout','security','password','device','two_factor','ip_address')): return 'Security'
    if any(x in n for x in ('ads','advertis','off_meta','off_facebook','ad_interest','topics')): return 'Ads and interests'
    if any(x in n for x in ('followers','following','connections','contacts','blocked','restricted','close_friends','follow_request')): return 'Contacts and accounts'
    if any(x in n for x in ('/posts','/stories','/reels','/highlights','content/','media/','posts.json','stories.json')): return 'Posts and stories'
    if any(x in n for x in ('personal_information','profile','settings','preferences','account_information','information_about_you')): return 'Profile and settings'
    return 'Other'

class Archive:
    def __init__(self,paths):
        self.paths=[Path(p) for p in paths]; self.zips=[]; self.files={}; self.duplicates=[]; self.unsafe=0; self.media_kinds={}; self.media_dates=None; self.media_date_errors=0
        try:
            for path in self.paths:
                if path.is_dir():
                    root=path.resolve()
                    for p in path.rglob('*'):
                        if p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(root): self.add(p.relative_to(path).as_posix(),(None,p,p.stat().st_size))
                else:
                    z=zipfile.ZipFile(path); self.zips.append(z)
                    for info in z.infolist():
                        if not info.is_dir(): self.add(info.filename,(z,info,info.file_size))
            if not self.files: raise ValueError('The export contains no readable files.')
            self.bybase=defaultdict(list)
            for n in self.files: self.bybase[PurePosixPath(n).name].append(n)
        except Exception:
            self.close(); raise
    def add(self,name,entry):
        n=normalized(name)
        if not n: self.unsafe+=1; return
        if n in self.files: self.duplicates.append(n); return
        self.files[n]=entry
    def close(self):
        for z in self.zips: z.close()
    def open(self,name):
        z,p,_=self.files[name]; return z.open(p) if z else p.open('rb')
    def read(self,name,limit=MAX_FILE):
        if self.files[name][2]>limit: raise ValueError('The file is too large to display in memory.')
        with self.open(name) as f:
            b=f.read(limit+1)
            if len(b)>limit: raise ValueError('File size limit exceeded.')
            return b
    def obj(self,name): return fix(json.loads(self.read(name).decode('utf-8-sig')))
    def resolve(self,uri,source=''):
        n=normalized(uri)
        if not n: return None
        if n in self.files: return n
        rel=normalized(str(PurePosixPath(source).parent / n))
        if rel in self.files: return rel
        matches=[x for x in self.bybase.get(PurePosixPath(n).name,[]) if x.endswith('/'+n) or n.endswith('/'+x)]
        if len(matches)==1: return matches[0]
        if source:
            prefix=str(PurePosixPath(source).parent)+'/'; local=[x for x in self.bybase.get(PurePosixPath(n).name,[]) if x.startswith(prefix)]
            if len(local)==1: return local[0]
        return None
    def kind(self,name):
        if name not in self.media_kinds: self.media_kinds[name]=media_kind(name,self)
        return self.media_kinds[name]
    def index_media_dates(self):
        """Use explicit metadata only, never archive or extraction timestamps."""
        if self.media_dates is not None: return self.media_dates
        dates={}; self.media_date_errors=0
        def walk(node, source, inherited=None, in_message=False):
            if isinstance(node, dict):
                own=next((v for k in ('timestamp_ms','creation_timestamp','timestamp','taken_at','created_at') if (v:=timestamp_seconds(node.get(k))) is not None),None)
                stamp=inherited if in_message and inherited is not None else (own if own is not None else inherited)
                for key in ('uri','path','file_path','media_path'):
                    v=node.get(key)
                    if stamp is None or not isinstance(v,str) or Path(v).suffix.lower() not in MEDIA: continue
                    n=self.resolve(v,source)
                    if n:
                        priority=2 if in_message else 1
                        old=dates.get(n)
                        if old is None or priority>old[1] or (priority==old[1] and stamp<old[0]):
                            dates[n]=(stamp,priority)
                for k,v in node.items():
                    if isinstance(v,(dict,list)):
                        walk(v,source,stamp,in_message)
            elif isinstance(node,list):
                for v in node: walk(v,source,inherited,in_message)
        for n in self.files:
            if not n.lower().endswith('.json'): continue
            is_chat=bool(CHAT_RE.fullmatch(PurePosixPath(n).name))
            if not is_chat and category(n)!='Posts and stories': continue
            try:
                obj=self.obj(n)
                if is_chat:
                    rows=obj.get('messages',[]) if isinstance(obj,dict) else obj
                    if not isinstance(rows,list): raise ValueError('Unknown message format')
                    for row in rows:
                        if isinstance(row,dict):
                            sent=timestamp_seconds(row.get('timestamp_ms'))
                            if sent is not None: walk(row,n,sent,True)
                            else: walk(row,n)
                else: walk(obj,n)
            except (ValueError,TypeError,OSError,RuntimeError,zipfile.BadZipFile,RecursionError):
                self.media_date_errors+=1
        self.media_dates=dates
        return dates
    def media_date(self,name):
        return self.index_media_dates().get(name,(None,0))[0]
    def followers(self):
        # A full Instagram export can also include Threads follower lists.
        # Exclude Threads before pairing files or checking for duplicates.
        # Keep the existing ambiguity checks for multiple Instagram exports.
        def instagram_path(name):
            return 'threads' not in {part.casefold() for part in PurePosixPath(name).parent.parts}
        names=[n for n in self.files if instagram_path(n)]
        if any(instagram_path(n) and re.fullmatch(r'(followers|following)(?:_\d+)?\.(json|html)',PurePosixPath(n).name,re.I) for n in self.duplicates):
            raise ValueError('Duplicate Instagram follower lists. Select parts of only one export.')
        return load_lists(names,self.read)
    def chats(self):
        result=defaultdict(list)
        for n in self.files:
            if CHAT_RE.fullmatch(PurePosixPath(n).name): result[str(PurePosixPath(n).parent)].append(n)
        return {k:sorted(v) for k,v in sorted(result.items())}
    def messages(self,names):
        msgs=[]; names_seen=[]; titles=[]; errors=[]
        for n in names:
            try:
                o=self.obj(n); rows=o.get('messages',[]) if isinstance(o,dict) else o
                if not isinstance(rows,list): raise ValueError('Unknown message format')
                if isinstance(o,dict):
                    titles.append(o.get('title','')); names_seen.extend(p.get('name','') for p in o.get('participants',[]) if isinstance(p,dict))
                for r in rows:
                    if isinstance(r,dict): msgs.append((r,n))
            except Exception as e: errors.append(f'{n}: {e}')
        def ts(m):
            try: return float(m[0].get('timestamp_ms',0) or 0)
            except (TypeError,ValueError): return 0
        msgs.sort(key=ts); return msgs, sorted(set(filter(None,names_seen))), next((t for t in titles if t),''),errors

def record_rows(obj):
    if isinstance(obj,list): return obj
    if isinstance(obj,dict):
        lists=[(k,v) for k,v in obj.items() if isinstance(v,list)]
        if lists:
            return [{'group':k,**r} if isinstance(r,dict) else {'group':k,'value':r} for k,v in lists for r in v] + [{k:v} for k,v in obj.items() if not isinstance(v,list)]
        return [obj]
    return [obj]

def flatten(obj,prefix=''):
    if isinstance(obj,dict):
        for k,v in obj.items(): yield from flatten(v,f'{prefix}.{k}' if prefix else k)
    elif isinstance(obj,list):
        for i,v in enumerate(obj): yield from flatten(v,f'{prefix}[{i}]')
    else: yield prefix,obj

def row_summary(obj):
    fields=list(flatten(obj)); ds=next((date(v) for k,v in fields if k.lower().endswith(('timestamp','timestamp_ms','creation_timestamp'))),'')
    preferred=[str(v) for k,v in fields if isinstance(v,str) and k.lower().split('.')[-1] in ('value','title','content','comment','text','username','name','href','uri') and v]
    rest=[str(v) for k,v in fields if isinstance(v,str) and v and k!='group']
    return ds,' | '.join(dict.fromkeys(preferred or rest))[:450] or str(obj)[:450]

def attachments(obj,archive,source):
    result=[]
    for k,v in flatten(obj):
        if isinstance(v,str) and Path(v).suffix.lower() in MEDIA:
            resolved=archive.resolve(v,source)
            if resolved and resolved not in result: result.append(resolved)
    return result

class PlainHTML(HTMLParser):
    def __init__(self): super().__init__(convert_charrefs=True); self.parts=[]; self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'): self.skip+=1
        elif tag in ('p','div','br','li','tr','h1','h2','h3'): self.parts.append('\n')
    def handle_endtag(self,tag):
        if tag in ('script','style') and self.skip: self.skip-=1
    def handle_data(self,data):
        if not self.skip: self.parts.append(data)

class Analyzer(Tracker):
    def __init__(self):
        self.archive=None; self.preview_followers=None; self.temp=tempfile.TemporaryDirectory(prefix='instagram_analyzer_'); self.temporary_files={}; self.chat_rows=[]; self.chat_filtered=[]; self.chat_page=0; self.data_rows=[]; self.data_filtered=[]; self.data_page=0; self.media_page=0; self.media_filtered=[]; self.photo=None
        super().__init__(); self.title(APP); self.geometry('1320x980'); self.minsize(1000,700); self.resizable(True,True); self.protocol('WM_DELETE_WINDOW',self.on_close)
    def build_ui(self):
        header=tk.Frame(self,bg=BG); header.pack(fill='x',padx=20,pady=(14,9))
        left=tk.Frame(header,bg=BG); left.pack(side='left'); self.label(left,APP,23,bold=True).pack(anchor='w'); self.label(left,'PRIVATE ARCHIVE  /  OFFLINE  /  VERSION 2.1.0',9,MUTED).pack(anchor='w')
        ttk.Button(header,text='Import ZIP (multiple parts)',style='Accent.TButton',command=self.import_zip).pack(side='right',padx=5)
        ttk.Button(header,text='Open folder',command=self.import_folder).pack(side='right',padx=5)
        ttk.Button(header,text='Close archive',command=self.close_archive).pack(side='right',padx=5)
        self.global_status=self.label(self,'Waiting for an Instagram export (JSON recommended; HTML follower lists supported).',10,MUTED,anchor='w'); self.global_status.pack(side='bottom',fill='x',padx=20,pady=8)
        s=ttk.Style(self)
        s.configure('Analyzer.TNotebook', background=BG, borderwidth=0, bordercolor=BORDER,
                    lightcolor=BG, darkcolor=BG, tabmargins=(0, 0, 0, 0))
        s.configure('Analyzer.TNotebook.Tab', background=PANEL, foreground=MUTED,
                    padding=(17, 8), font=('Segoe UI', 10), bordercolor=BORDER,
                    lightcolor=PANEL, darkcolor=PANEL)
        # Remove only the tab's dotted focus decoration; retain keyboard focus
        # and the selected tab's existing color, font and padding.
        def without_tab_focus(layout):
            result = []
            for element, options in layout:
                options = dict(options)
                if 'children' in options:
                    options['children'] = without_tab_focus(options['children'])
                if element.rsplit('.', 1)[-1] == 'focus':
                    result.extend(options.get('children', []))
                else:
                    result.append((element, options))
            return result
        s.layout('Analyzer.TNotebook.Tab', without_tab_focus(s.layout('TNotebook.Tab')))
        # Clam has a built-in selected-tab padding of 6/4/6/2. Override it
        # explicitly so the selected tab never shrinks to the theme default.
        s.map('Analyzer.TNotebook.Tab',
              padding=[('selected', (20, 13)), ('!selected', (17, 8))],
              background=[('selected', '#5c3896'), ('active', CARD), ('!selected', PANEL)],
              foreground=[('selected', '#ffffff'), ('active', TEXT), ('!selected', MUTED)],
              font=[('selected', ('Segoe UI', 10, 'bold')), ('!selected', ('Segoe UI', 10))],
              bordercolor=[('selected', ACCENT), ('!selected', BORDER)],
              lightcolor=[('selected', '#5c3896'), ('!selected', PANEL)],
              darkcolor=[('selected', '#5c3896'), ('!selected', PANEL)])
        self.tabs=ttk.Notebook(self,style='Analyzer.TNotebook'); self.tabs.pack(fill='both',expand=True,padx=16,pady=4)
        self.pages={}
        for key,title in [('home','Overview'),('followers','Followers'),('chat','Messages'),('data','Activity and data'),('media','Gallery'),('files','All files')]:
            f=tk.Frame(self.tabs,bg=BG,width=1000,height=560); f.pack_propagate(False); self.tabs.add(f,text=title,sticky='nsew'); self.pages[key]=f
        self.follower_host=self.pages['followers']; super().build_ui()
        self.tree.bind('<Button-3>',self.follower_menu); self.tree.bind('<Double-1>',self.follower_open)
        ttk.Button(self.follower_host,text='Follower history chart',command=self.history_graph).pack(side='bottom',anchor='e',padx=24,pady=3)
        self.build_home(); self.build_chat(); self.build_data(); self.build_media(); self.build_files()
    def entry(self,parent,var):
        e=tk.Entry(parent,textvariable=var,bg=CARD,fg=TEXT,insertbackground=TEXT,relief='flat',highlightthickness=1,highlightbackground=BORDER,highlightcolor=ACCENT); e.pack(side='left',fill='x',expand=True,ipady=7,padx=5); return e
    def textview(self,parent):
        f=tk.Frame(parent,bg=PANEL); f.pack(fill='both',expand=True)
        t=tk.Text(f,bg=PANEL,fg=TEXT,insertbackground=TEXT,wrap='word',relief='flat',padx=12,pady=10,font=('Segoe UI',11)); sc=ttk.Scrollbar(f,command=t.yview); t.configure(yscrollcommand=sc.set); sc.pack(side='right',fill='y'); t.pack(fill='both',expand=True); t.config(state='disabled'); return t
    def settext(self,t,content):
        t.config(state='normal'); t.delete('1.0','end'); t.insert('end',content); t.config(state='disabled')
    def treeview(self,parent,cols):
        f=tk.Frame(parent,bg=PANEL); f.pack(fill='both',expand=True)
        t=ttk.Treeview(f,columns=[x[0] for x in cols],show='headings',selectmode='browse'); sc=ttk.Scrollbar(f,command=t.yview); t.config(yscrollcommand=sc.set); sc.pack(side='right',fill='y'); t.pack(fill='both',expand=True)
        for key,label,width in cols: t.heading(key,text=label); t.column(key,width=width,minwidth=60,stretch=True)
        return t
    def build_home(self):
        p=self.pages['home']; self.label(p,'Your Instagram in one archive',22,bold=True).pack(anchor='w',padx=20,pady=12)
        cards=tk.Frame(p,bg=BG); cards.pack(fill='x',padx=15,pady=8); self.home_cards={}
        for i,(k,title) in enumerate([('files','Files'),('chats','Conversations'),('images','Photos'),('videos','Videos'),('audio','Audio')]):
            cards.columnconfigure(i,weight=1); f=tk.Frame(cards,bg=CARD,padx=15,pady=14); f.grid(row=0,column=i,sticky='nsew',padx=5); self.label(f,title,10,MUTED,CARD).pack(anchor='w'); v=self.label(f,'—',26,TEXT,CARD,True); v.pack(anchor='w'); self.home_cards[k]=v
        self.home_text=self.textview(p); self.settext(self.home_text,'Import a ZIP or an extracted folder.\n\nIf Meta prepares several ZIP files for one export, select them together.\nCompare followers only between complete exports of the same account, from oldest to newest.\n\nMessages and other data are read directly from the archive and are not saved to history.');
    def build_chat(self):
        p=self.pages['chat']; split=tk.PanedWindow(p,orient='horizontal',bg=BORDER,sashwidth=5); split.pack(fill='both',expand=True,padx=8,pady=8)
        left=tk.Frame(split,bg=PANEL,padx=8,pady=8); right=tk.Frame(split,bg=BG,padx=8,pady=8); split.add(left,minsize=230,width=300); split.add(right,minsize=540)
        self.label(left,'Conversations',15,bg=PANEL,bold=True).pack(anchor='w'); bar=tk.Frame(left,bg=PANEL); bar.pack(fill='x',pady=6); self.chat_list_query=tk.StringVar(); self.entry(bar,self.chat_list_query); self.chat_list_query.trace_add('write',lambda *_: self.render_chat_list())
        self.chat_tree=self.treeview(left,[('chat','Conversation',240)]); self.chat_tree.bind('<<TreeviewSelect>>',self.select_chat)
        self.chat_title=self.label(right,'Select a conversation',17,bold=True); self.chat_title.pack(anchor='w'); self.chat_info=self.label(right,'',10,MUTED,wraplength=750,justify='left'); self.chat_info.pack(anchor='w',pady=4)
        bar=tk.Frame(right,bg=BG); bar.pack(fill='x',pady=5); self.chat_query=tk.StringVar(); self.entry(bar,self.chat_query); ttk.Button(bar,text='Search',command=self.filter_chat).pack(side='left'); self.chat_query_entry=bar.winfo_children()[0]; self.chat_query_entry.bind('<Return>',lambda e:self.filter_chat()); ttk.Button(bar,text='Statistics',command=self.chat_stats).pack(side='left',padx=5); ttk.Button(bar,text='Messages CSV',command=self.chat_csv).pack(side='left')
        own=tk.Frame(right,bg=BG); own.pack(fill='x'); self.label(own,'My name (for purple bubbles):',9,MUTED).pack(side='left'); self.own_name=ttk.Combobox(own,state='readonly',width=24); self.own_name.pack(side='left',padx=8); self.own_name.bind('<<ComboboxSelected>>',lambda e:self.render_chat())
        nav=tk.Frame(right,bg=BG); nav.pack(fill='x',pady=6); ttk.Button(nav,text='‹ Older',command=lambda:self.move_chat(-1)).pack(side='left'); self.chat_count=self.label(nav,'',10,MUTED); self.chat_count.pack(side='left',expand=True); ttk.Button(nav,text='Newer ›',command=lambda:self.move_chat(1)).pack(side='right')
        self.chat_text=self.textview(right); self.chat_text.tag_configure('mine',background='#6743a0',foreground='white',justify='right',lmargin1=100,lmargin2=100,rmargin=15,spacing1=5,spacing3=5); self.chat_text.tag_configure('other',background=CARD,foreground=TEXT,lmargin1=15,lmargin2=15,rmargin=100,spacing1=5,spacing3=5); self.chat_text.tag_configure('meta',foreground=MUTED,spacing1=8,spacing3=3); self.chat_text.tag_configure('attach',foreground='#cbb5ff',underline=True)
    def build_data(self):
        p=self.pages['data']; bar=tk.Frame(p,bg=BG); bar.pack(fill='x',padx=10,pady=10); self.group=ttk.Combobox(bar,state='readonly',values=GROUPS,width=27); self.group.pack(side='left'); self.group.bind('<<ComboboxSelected>>',lambda e:self.render_data_files()); self.group.set(GROUPS[0]); self.data_file=ttk.Combobox(bar,state='readonly',width=46); self.data_file.pack(side='left',fill='x',expand=True,padx=8); self.data_file.bind('<<ComboboxSelected>>',lambda e:self.load_data_file()); ttk.Button(bar,text='Load',command=self.load_data_file).pack(side='right')
        bar=tk.Frame(p,bg=BG); bar.pack(fill='x',padx=10,pady=4); self.data_query=tk.StringVar(); self.entry(bar,self.data_query).bind('<Return>',lambda e:self.filter_data()); ttk.Button(bar,text='Search',command=self.filter_data).pack(side='left'); ttk.Button(bar,text='Results CSV',command=self.data_csv).pack(side='right',padx=4)
        nav=tk.Frame(p,bg=BG); nav.pack(fill='x',padx=10,pady=4); ttk.Button(nav,text='‹ Previous',command=lambda:self.move_data(-1)).pack(side='left'); self.data_count=self.label(nav,'',10,MUTED); self.data_count.pack(side='left',expand=True); ttk.Button(nav,text='Next ›',command=lambda:self.move_data(1)).pack(side='right')
        split=tk.PanedWindow(p,orient='vertical',bg=BORDER,sashwidth=5); split.pack(fill='both',expand=True,padx=10,pady=7); top=tk.Frame(split,bg=PANEL); bottom=tk.Frame(split,bg=PANEL); split.add(top,minsize=180); split.add(bottom,minsize=150); self.data_tree=self.treeview(top,[('date','Date',160),('value','Record',800)]); self.data_tree.bind('<<TreeviewSelect>>',self.select_data); self.data_detail=self.textview(bottom); self.data_tree.bind('<Button-3>',self.data_menu); self.data_tree.bind('<Double-1>',self.data_open)
        self.data_link_bar=tk.Frame(bottom,bg=PANEL); self.data_link_bar.pack(fill='x',pady=3)
        self.data_attachments=ttk.Combobox(bottom,state='readonly'); self.data_attachments.pack(fill='x',pady=3); ttk.Button(bottom,text='Open selected media',command=lambda:self.open_media(self.data_attachments.get())).pack(anchor='e')
    def build_media(self):
        p=self.pages['media']; bar=tk.Frame(p,bg=BG); bar.pack(fill='x',padx=10,pady=8); self.media_type=ttk.Combobox(bar,state='readonly',values=['All','Photos','Videos','Audio','Unknown'],width=18); self.media_type.set('All'); self.media_type.pack(side='left'); self.media_type.bind('<<ComboboxSelected>>',lambda e:self.filter_media()); self.media_query=tk.StringVar(); self.entry(bar,self.media_query).bind('<Return>',lambda e:self.filter_media()); ttk.Button(bar,text='Search',command=self.filter_media).pack(side='left'); self.media_sort=ttk.Combobox(bar,state='readonly',values=['File path','Newest first','Oldest first'],width=15); self.media_sort.set('File path'); self.media_sort.pack(side='left',padx=(8,0)); self.media_sort.bind('<<ComboboxSelected>>',lambda e:self.filter_media())
        nav=tk.Frame(p,bg=BG); nav.pack(fill='x',padx=10,pady=4); ttk.Button(nav,text='‹ Previous',command=lambda:self.move_media(-1)).pack(side='left'); self.media_count=self.label(nav,'',10,MUTED); self.media_count.pack(side='left',expand=True); ttk.Button(nav,text='Next ›',command=lambda:self.move_media(1)).pack(side='right')
        split=tk.PanedWindow(p,orient='horizontal',bg=BORDER,sashwidth=5); split.pack(fill='both',expand=True,padx=10,pady=6); left=tk.Frame(split,bg=PANEL); right=tk.Frame(split,bg=PANEL,padx=8,pady=8); split.add(left,minsize=350,width=610,stretch='always'); split.add(right,minsize=300,width=520,stretch='always'); right.pack_propagate(False); self.media_tree=self.treeview(left,[('path','File / path',295),('date','Date',145),('kind','Type',75),('size','MB',60)]); self.media_tree.bind('<<TreeviewSelect>>',self.preview_media); self.media_tree.bind('<Double-1>',self.media_open_row); self.media_tree.bind('<Button-3>',self.media_menu); self.media_tree.heading('date',command=self.toggle_media_date)
        self.media_preview=self.label(right,'Select a photo, video or audio file.',11,MUTED,PANEL,wraplength=440); self.media_preview.pack(fill='both',expand=True); self.media_preview.bind('<Double-1>',lambda e:self.open_media(self.selected_media())); self.media_info=self.label(right,'',9,MUTED,PANEL,wraplength=440); self.media_info.pack(fill='x'); ttk.Button(right,text='Open full size / Play',command=lambda:self.open_media(self.selected_media())).pack(fill='x',pady=4); ttk.Button(right,text='Save a copy',command=lambda:self.save_media(self.selected_media())).pack(fill='x')
    def build_files(self):
        p=self.pages['files']; bar=tk.Frame(p,bg=BG); bar.pack(fill='x',padx=10,pady=8); self.files_query=tk.StringVar(); self.entry(bar,self.files_query).bind('<Return>',lambda e:self.render_files()); ttk.Button(bar,text='Search files',command=self.render_files).pack(side='left'); self.file_count=self.label(bar,'',10,MUTED); self.file_count.pack(side='right'); split=tk.PanedWindow(p,orient='vertical',bg=BORDER,sashwidth=5); split.pack(fill='both',expand=True,padx=10,pady=6); a=tk.Frame(split,bg=PANEL); b=tk.Frame(split,bg=PANEL); split.add(a,minsize=200); split.add(b,minsize=180); self.files_tree=self.treeview(a,[('path','Archive path',800),('size','MB',75)]); self.files_tree.bind('<<TreeviewSelect>>',self.preview_file); self.file_detail=self.textview(b); ttk.Button(b,text='Open selected media',command=lambda:self.open_media(self.selected_file())).pack(anchor='e')
    def history_graph(self):
        if not self.history:
            messagebox.showinfo('History','Save at least one snapshot first.',parent=self); return
        w=tk.Toplevel(self); w.title('Follower history'); w.geometry('780x460'); w.configure(bg=BG)
        self.label(w,'Account counts over time',18,bold=True).pack(anchor='w',padx=18,pady=12)
        c=tk.Canvas(w,bg=PANEL,highlightthickness=0,height=260); c.pack(fill='both',expand=True,padx=15)
        def draw(e=None):
            c.delete('all'); width=max(c.winfo_width(),100); height=max(c.winfo_height(),100); x0=65; x1=width-24; y0=height-35; y1=20
            series=[[len(s[k]) for s in self.history] for k in ('followers','following')]; high=max(1,max(max(v) for v in series)); n=len(self.history)
            for i in range(5):
                y=y0-(y0-y1)*i/4; c.create_line(x0,y,x1,y,fill=BORDER); c.create_text(x0-8,y,text=str(round(high*i/4)),anchor='e',fill=MUTED)
            for vals,color in zip(series,(ACCENT,'#38bdb1')):
                pts=[(x0+(x1-x0)*i/max(1,n-1),y0-(y0-y1)*v/high) for i,v in enumerate(vals)]
                if n>1: c.create_line(*[v for p in pts for v in p],fill=color,width=3)
                for x,y in pts: c.create_oval(x-3,y-3,x+3,y+3,fill=color,outline='')
            c.create_text(x0,y0+16,text='First import',anchor='w',fill=MUTED); c.create_text(x1,y0+16,text='Last import',anchor='e',fill=MUTED)
        c.bind('<Configure>',draw); self.label(w,'Purple: followers     Teal: following',10,MUTED).pack(pady=5)
        self.label(w,f'{len(self.history)} saved snapshots • import time, not time of change',10,MUTED).pack(pady=(0,8))
    def import_zip(self):
        paths=filedialog.askopenfilenames(parent=self,title='Select ZIP parts of ONE export',filetypes=[('ZIP archive','*.zip')]);
        if paths: self.load_archive(paths)
    def import_folder(self):
        p=filedialog.askdirectory(parent=self,title='Select the folder of one export');
        if p: self.load_archive([p])
    def import_path(self,p): self.load_archive([p])
    def load_archive(self,paths):
        self.configure(cursor='watch'); self.update_idletasks(); a=None
        try:
            a=Archive(paths)
            if a.duplicates and not messagebox.askyesno('Duplicate paths',f'{len(a.duplicates)} duplicate file names. The first copies will be used; duplicate follower lists will not be saved. Continue?',parent=self): a.close(); return
            self.close_archive(); self.archive=a; a=None; self.refresh_archive()
            self.global_status.config(text=f'Archive opened: {len(self.archive.files):,} files • {len(paths)} sources • local'.replace(',',' '))
            try:
                data=self.archive.followers()
                # Display the imported lists immediately, even when the user declines history.
                self.preview_followers=data
                self.refresh_history()
                self.search_var.set('')
                self.select_category('followers')
                self.tabs.select(self.pages['followers'])
                self.status.config(text=f'Archive: {len(data["followers"])} followers / {len(data["following"])} following (not saved).')
                same=self.history and set(self.history[-1]['followers'])==data['followers'] and set(self.history[-1]['following'])==data['following']
                if same:
                    self.preview_followers=None; self.refresh_history()
                    self.status.config(text='Lists match the last import; history unchanged.')
                elif not self.history_ok:
                    messagebox.showwarning('History unavailable','Lists are displayed, but existing history is corrupted and will not be overwritten.',parent=self)
                elif messagebox.askyesno('Follower history',f'{len(data["followers"])} followers / {len(data["following"])} following.\n\nIs this a complete export of the same account, newer than the last saved import (if any)?\nYes = save snapshot. No = view without saving.',parent=self):
                    try:
                        h=self.history+[snapshot(data)]; save_history(h); self.history=h
                        self.preview_followers=None; self.refresh_history(); self.status.config(text='New snapshot saved.')
                    except Exception as e:
                        messagebox.showwarning('Could not save history',f'Lists remain visible without saving.\n{e}',parent=self)
                self.global_status.config(text=f'Archive opened: {len(data["followers"])} followers / {len(data["following"])} following • local')
            except Exception as e:
                self.status.config(text='Follower import failed. Saved history is not the current archive.')
                self.global_status.config(text='Archive opened; follower import failed. Saved history is not current archive data.')
                self.tabs.select(self.pages['followers'])
                found=[n for n in self.archive.files if re.search(r'followers|following',PurePosixPath(n).name,re.I)]
                report='\n'.join(found[:20]) or '(none)'
                messagebox.showwarning('Follower import failed',f'{e}\n\nFollower-related files found ({len(found)}):\n{report}\n\nSelect all ZIP parts of one export or open the extracted folder. Existing history was not changed.',parent=self)
        except Exception as e:
            if a: a.close()
            messagebox.showerror('Import failed',str(e),parent=self)
        finally: self.configure(cursor='')
    def refresh_history(self):
        super().refresh_history()
        if self.preview_followers is not None:
            self.history_combo['values']=list(self.history_combo['values'])+['Current archive (not saved)']
            self.history_combo.current(len(self.history)); self.choose_history()
    def choose_history(self,event=None):
        if self.preview_followers is not None and self.history_combo.current()==len(self.history):
            from tracker import compute
            self.current_index=-1
            self.results=compute(self.preview_followers)
            self.update_results()
            self.compare_label.config(text='Current archive • not saved')
        else:
            super().choose_history(event)
    def close_archive(self):
        self.preview_followers=None
        self.refresh_history()
        if self.archive: self.archive.close(); self.archive=None
        self.chat_rows=[]; self.chat_filtered=[]; self.data_rows=[]; self.data_filtered=[]; self.media_filtered=[]; self.chat_page=self.data_page=self.media_page=0
        self.chat_tree.delete(*self.chat_tree.get_children()); self.chat_title.config(text='Select a conversation'); self.chat_info.config(text=''); self.own_name.set(''); self.own_name['values']=[]; self.settext(self.chat_text,''); self.chat_count.config(text=''); self.render_data_files(); self.filter_media(); self.render_files(); self.settext(self.file_detail,'')
        for v in self.home_cards.values(): v.config(text='—')
        self.settext(self.home_text,'Archive closed. Follower history remains saved.'); self.global_status.config(text='Archive closed.'); self.media_preview.config(image='',text='Select a media file.'); self.photo=None; self.media_info.config(text='')
        # Clear only copies made by this app. An external player may keep a handle open on Windows.
        for p in list(self.temporary_files.values()):
            try:
                p.unlink(missing_ok=True)
                if p.parent != Path(self.temp.name): p.parent.rmdir()
            except OSError: pass
        self.temporary_files.clear()
    def refresh_archive(self):
        a=self.archive; names=list(a.files); types=Counter(a.kind(n) for n in names if Path(n).suffix.lower() in MEDIA); cats=Counter(category(n) for n in names if Path(n).suffix.lower() in TEXT_EXT); self.chat_groups=a.chats()
        values={'files':len(names),'chats':len(self.chat_groups),'images':types['Photos'],'videos':types['Videos'],'audio':types['Audio']}
        for k,v in values.items(): self.home_cards[k].config(text=f'{v:,}'.replace(',',' '))
        report='EXPORT CONTENTS\n\n'+'\n'.join(f'{g}: {cats[g]} data files' for g in GROUPS if cats[g])+'\n\nTotal uncompressed size: %.2f GB'%(sum(v[2] for v in a.files.values())/1024**3)
        if types['Unknown']: report+=f'\nMedia with unrecognized tracks: {types["Unknown"]} (Gallery → Unknown or All)'
        if a.duplicates: report+=f'\nDuplicate paths (first copy used): {len(a.duplicates)}'
        if a.unsafe: report+=f'\nUnsafe paths skipped: {a.unsafe}'
        report+='\n\nExplore the tabs. File counts are not activity counts. Unknown structures can be found in All files. Chat content loads when selected.\n\nRecords are read from the export, not live Instagram.'
        self.settext(self.home_text,report); self.render_chat_list(); self.render_data_files(); self.filter_media(); self.render_files()
    def render_chat_list(self):
        if not hasattr(self,'chat_tree'): return
        self.chat_tree.delete(*self.chat_tree.get_children()); self.chat_ids={}; q=self.chat_list_query.get().casefold()
        if not self.archive: return
        for i,k in enumerate(self.chat_groups):
            name=PurePosixPath(k).name; label=re.sub(r'_\d+$','',name).replace('_',' ')
            if q not in k.casefold(): continue
            iid=str(i); self.chat_ids[iid]=k; self.chat_tree.insert('','end',iid=iid,values=(label,))
    def select_chat(self,e=None):
        sel=self.chat_tree.selection()
        if not sel or not self.archive: return
        key=self.chat_ids.get(sel[0]);
        if not key: return
        self.configure(cursor='watch'); self.update_idletasks()
        try:
            self.chat_rows,people,title,errors=self.archive.messages(self.chat_groups[key]); self.chat_title.config(text=title or PurePosixPath(key).name); self.chat_info.config(text=f'{len(self.chat_rows):,} messages • '+', '.join(people)+(f' • {len(errors)} unreadable parts' if errors else ''))
            if errors: messagebox.showwarning('Some parts could not be loaded','\n'.join(errors)[:4000],parent=self)
            previous=self.own_name.get(); self.own_name['values']=['']+people; self.own_name.set(previous if previous in people else ''); self.chat_query.set(''); self.filter_chat()
        finally: self.configure(cursor='')
    def filter_chat(self):
        q=self.chat_query.get().casefold().strip(); self.chat_filtered=[x for x in self.chat_rows if not q or q in json.dumps(x[0],ensure_ascii=False).casefold()]; self.chat_page=max(0,(len(self.chat_filtered)-1)//80); self.render_chat()
    def move_chat(self,d): self.chat_page=max(0,min(max(0,(len(self.chat_filtered)-1)//80),self.chat_page+d)); self.render_chat()
    def render_chat(self):
        t=self.chat_text; t.config(state='normal'); t.delete('1.0','end'); start=self.chat_page*80; total=len(self.chat_filtered); own=self.own_name.get()
        for i,(m,source) in enumerate(self.chat_filtered[start:start+80]):
            sender=str(m.get('sender_name','Unknown')); t.insert('end',f'{sender}  •  {date(m.get("timestamp_ms"))}\n','meta'); tag='mine' if own and own==sender else 'other'; text=m.get('content') or ''
            if not isinstance(text,str): text=str(text)
            share=m.get('share'); reactions=m.get('reactions');
            if share: text+='\nShared: '+json.dumps(share,ensure_ascii=False)
            if reactions: text+='\nReactions: '+', '.join(str(r.get('reaction',''))+' '+str(r.get('actor','')) if isinstance(r,dict) else str(r) for r in reactions)
            paths=attachments(m,self.archive,source) if self.archive else []
            if not text and not paths: text='[Message without text / unavailable attachment]'
            if text: t.insert('end',text.strip()+'\n',tag)
            for j,path in enumerate(paths):
                link=f'file_{i}_{j}'; t.tag_configure(link,foreground='#cbb5ff',underline=True); t.insert('end','  ▷ '+PurePosixPath(path).name+'\n',(tag,link)); t.tag_bind(link,'<Button-1>',lambda e,p=path:self.open_media(p))
            t.insert('end','\n')
        t.config(state='disabled'); t.see('end'); self.chat_count.config(text=f'{start+1 if total else 0}–{min(start+80,total)} / {total} messages')
    def chat_stats(self):
        if not self.chat_rows: return
        senders=Counter(str(m.get('sender_name','?')) for m,_ in self.chat_rows); months=Counter(date(m.get('timestamp_ms'))[3:10] for m,_ in self.chat_rows if date(m.get('timestamp_ms'))); days=Counter(date(m.get('timestamp_ms'))[:10] for m,_ in self.chat_rows if date(m.get('timestamp_ms'))); words=Counter(w.casefold() for m,_ in self.chat_rows for w in re.findall(r'[^\W\d_]{3,}',str(m.get('content','')),re.UNICODE)); emojis=Counter(c for m,_ in self.chat_rows for c in str(m.get('content','')) if 0x1F300<=ord(c)<=0x1FAFF or c in '❤♥☺☹')
        win=tk.Toplevel(self); win.title('Conversation statistics'); win.geometry('650x650'); win.config(bg=BG); t=self.textview(win)
        fmt=lambda c,n: '\n'.join(f'{k}: {v}' for k,v in c.most_common(n))
        self.settext(t,f'TOTAL MESSAGES: {len(self.chat_rows)}\n\nBY SENDER\n{fmt(senders,100)}\n\nMOST ACTIVE DAYS\n{fmt(days,10)}\n\nMOST ACTIVE MONTHS\n{fmt(months,24)}\n\nMOST COMMON WORDS (no language filter)\n{fmt(words,20)}\n\nEMOJI (individual characters)\n{fmt(emojis,20)}')
    def chat_csv(self):
        self.write_csv('messages.csv',['date','sender','text','attachments'],[(date(m.get('timestamp_ms')),m.get('sender_name',''),m.get('content',''),' | '.join(attachments(m,self.archive,s))) for m,s in self.chat_filtered] if self.archive else [])
    def render_data_files(self):
        names=sorted(n for n in self.archive.files if category(n)==self.group.get() and Path(n).suffix.lower() in TEXT_EXT) if self.archive else []
        self.data_file['values']=names; self.data_file.set(names[0] if names else ''); self.load_data_file()
    def load_data_file(self):
        n=self.data_file.get(); self.data_rows=[]; self.data_source=n; self.data_query.set(''); self.settext(self.data_detail,''); self.clear_data_links(); self.data_attachments.set(''); self.data_attachments['values']=[]
        if self.archive and n in self.archive.files:
            try:
                if n.lower().endswith('.json'): self.data_rows=record_rows(self.archive.obj(n))
                else: self.data_rows=[{'text':self.read_text(n)}]
            except Exception as e: self.settext(self.data_detail,str(e))
        self.filter_data()
    def filter_data(self):
        q=self.data_query.get().casefold().strip(); self.data_filtered=[x for x in self.data_rows if not q or q in json.dumps(x,ensure_ascii=False).casefold()]; self.data_page=0; self.render_data()
    def move_data(self,d): self.data_page=max(0,min(max(0,(len(self.data_filtered)-1)//300),self.data_page+d)); self.render_data()
    def render_data(self):
        self.data_tree.delete(*self.data_tree.get_children()); self.clear_data_links(); self.settext(self.data_detail,''); self.data_attachments.set(''); self.data_attachments['values']=[]; start=self.data_page*300; total=len(self.data_filtered)
        for i,r in enumerate(self.data_filtered[start:start+300],start): self.data_tree.insert('','end',iid=str(i),values=row_summary(r))
        self.data_count.config(text=f'{start+1 if total else 0}–{min(start+300,total)} / {total} records')
    def select_data(self,e=None):
        sel=self.data_tree.selection()
        if not sel or not self.archive: return
        r=self.data_filtered[int(sel[0])]; self.settext(self.data_detail,json.dumps(r,ensure_ascii=False,indent=2)); a=attachments(r,self.archive,self.data_source); self.data_attachments['values']=a; self.data_attachments.set(a[0] if a else ''); self.show_data_links(r)
    def data_csv(self): self.write_csv('activity.csv',['date','record','JSON'],[(*row_summary(r),json.dumps(r,ensure_ascii=False)) for r in self.data_filtered])
    def write_csv(self,filename,headers,rows):
        if not rows: return
        p=filedialog.asksaveasfilename(parent=self,initialfile=filename,defaultextension='.csv',filetypes=[('CSV','*.csv')]);
        if not p: return
        def safe(x):
            s=str(x or ''); return "'"+s if s.lstrip().startswith(('=','+','-','@')) or s.startswith(('\t','\r','\n')) else s
        try:
            with open(p,'w',encoding='utf-8-sig',newline='') as f:
                w=csv.writer(f,delimiter=';'); w.writerow(headers); w.writerows([[safe(x) for x in r] for r in rows])
        except OSError as e: messagebox.showerror('CSV error',str(e),parent=self)
    def filter_media(self):
        q=self.media_query.get().casefold(); kind=self.media_type.get(); self.media_filtered=sorted(n for n in self.archive.files if Path(n).suffix.lower() in MEDIA and q in n.casefold() and (kind=='All' or self.archive.kind(n)==kind)) if self.archive else []
        if self.archive:
            self.archive.index_media_dates()
            order=self.media_sort.get()
            if order!='File path':
                def key(n):
                    t=self.archive.media_date(n)
                    return (t is None, 0 if t is None else (-t if order=='Newest first' else t),n)
                self.media_filtered.sort(key=key)
        self.media_page=0; self.render_media()
    def move_media(self,d): self.media_page=max(0,min(max(0,(len(self.media_filtered)-1)//300),self.media_page+d)); self.render_media()
    def render_media(self):
        self.media_tree.delete(*self.media_tree.get_children()); self.media_preview.config(image='',text='Select a media file.'); self.photo=None; self.media_info.config(text=''); start=self.media_page*300; total=len(self.media_filtered)
        for i,n in enumerate(self.media_filtered[start:start+300],start): self.media_tree.insert('','end',iid=str(i),values=(n,date(self.archive.media_date(n)) or 'Unknown',self.archive.kind(n),f'{self.archive.files[n][2]/1024**2:.2f}'))
        self.media_count.config(text=f'{start+1 if total else 0}–{min(start+300,total)} / {total} media files' + (f' • {self.archive.media_date_errors} metadata files skipped' if self.archive and self.archive.media_date_errors else ''))
    def selected_media(self):
        s=self.media_tree.selection(); return self.media_filtered[int(s[0])] if s else None
    def preview_media(self,e=None):
        n=self.selected_media(); self.media_preview.config(image='',text=''); self.photo=None
        if not n or not self.archive: return
        kind=self.archive.kind(n); stamp,priority=self.archive.index_media_dates().get(n,(None,0)); self.media_info.config(text=f'{kind} • {n}\n'+(('Sent: ' if priority==2 else 'Export metadata: ')+date(stamp) if stamp is not None else 'Date unavailable in export'))
        if kind!='Photos': self.media_preview.config(text=f'{kind}\nOpen full size / Play to view the file.'); return
        # Keep the larger preview inside the available gallery panel.
        preview_width=min(520,max(1,self.media_preview.winfo_width()-16))
        preview_height=min(440,max(1,self.media_preview.winfo_height()-16))
        try:
            import io
            from PIL import Image,ImageTk
            with Image.open(io.BytesIO(self.archive.read(n,64*1024**2))) as im:
                im.thumbnail((preview_width,preview_height)); self.photo=ImageTk.PhotoImage(im.copy())
            self.media_preview.config(image=self.photo)
        except ImportError:
            try:
                if Path(n).suffix.lower() not in {'.png','.gif'}: raise ValueError()
                im=tk.PhotoImage(data=self.archive.read(n,32*1024**2)); ratio=max(1,(max(im.width()/preview_width,im.height()/preview_height).__ceil__())); self.photo=im.subsample(ratio,ratio); self.media_preview.config(image=self.photo)
            except Exception: self.media_preview.config(text='Preview unavailable.\nOpen the photo in your photo viewer.')
        except Exception: self.media_preview.config(text='Preview unavailable.\nTry opening the media file.')
    def copy_text(self,value):
        if value is not None:
            self.clipboard_clear(); self.clipboard_append(str(value))
            self.global_status.config(text='Copied to clipboard.')
    def open_url(self,url):
        # Only an explicit user action can open a validated Instagram URL.
        if not url: return
        if not (post_url(url)==url or re.fullmatch(r'https://www\.instagram\.com/[A-Za-z0-9._]{1,30}/',url)): return
        try:
            if not webbrowser.open(url): messagebox.showwarning('Browser unavailable','Could not open your default browser.',parent=self)
        except Exception as e: messagebox.showerror('Could not open browser',str(e),parent=self)
    def clicked_row(self,tree,event):
        row=tree.identify_row(event.y)
        if not row or tree.identify_region(event.x,event.y) not in ('cell','tree'): return None
        tree.selection_set(row); tree.focus(row)
        return row
    def popup(self,event,items):
        menu=tk.Menu(self,tearoff=False,bg=CARD,fg=TEXT,activebackground=ACCENT,activeforeground='white')
        for label,action in items:
            menu.add_command(label=label,command=action) if action else menu.add_separator()
        try: menu.tk_popup(event.x_root,event.y_root)
        finally: menu.grab_release()
    def follower_open(self,event):
        row=self.clicked_row(self.tree,event)
        if row: self.open_url(profile_url(self.tree.set(row,'user')))
        return 'break'
    def follower_menu(self,event):
        row=self.clicked_row(self.tree,event)
        if not row: return
        name=self.tree.set(row,'user'); url=profile_url(name)
        items=[('Copy username',lambda:self.copy_text(name))]
        if url: items=[('Open Instagram profile',lambda:self.open_url(url)),('Copy profile URL',lambda:self.copy_text(url)),('',None)]+items
        self.popup(event,items); return 'break'
    def clear_data_links(self):
        for w in self.data_link_bar.winfo_children(): w.destroy()
    def show_data_links(self,record):
        self.clear_data_links(); links,owner,comment=activity_actions(record)
        for i,url in enumerate(links[:4],1):
            label='Open on Instagram' if len(links)==1 else f'Open post {i}'
            ttk.Button(self.data_link_bar,text=label,command=lambda u=url:self.open_url(u)).pack(side='left',padx=3)
        if profile_url(owner): ttk.Button(self.data_link_bar,text="Open author's profile",command=lambda:self.open_url(profile_url(owner))).pack(side='left',padx=3)
        if comment is not None and not links: self.label(self.data_link_bar,'Post link not in export.',9,MUTED,PANEL).pack(side='left',padx=5)
    def data_menu(self,event):
        row=self.clicked_row(self.data_tree,event)
        if not row: return
        record=self.data_filtered[int(row)]; links,owner,comment=activity_actions(record); items=[]
        for i,url in enumerate(links,1):
            suffix='' if len(links)==1 else f' {i}'
            items.extend([('Open on Instagram'+suffix,lambda u=url:self.open_url(u)),('Copy link'+suffix,lambda u=url:self.copy_text(u))])
        url=profile_url(owner)
        if url: items.extend([("Open author's profile",lambda:self.open_url(url)),('Copy profile URL',lambda:self.copy_text(url)),('Copy username',lambda:self.copy_text(owner))])
        if comment is not None: items.append(('Copy comment',lambda:self.copy_text(comment)))
        items.append(('Copy entire record',lambda:self.copy_text(json.dumps(record,ensure_ascii=False,indent=2))))
        self.popup(event,items); return 'break'
    def data_open(self,event):
        row=self.clicked_row(self.data_tree,event)
        if not row: return
        links,owner,comment=activity_actions(self.data_filtered[int(row)])
        if len(links)==1: self.open_url(links[0])
        elif len(links)>1: self.data_menu(event)
        else: self.select_data(); self.global_status.config(text='No direct post link in this record. Right-click for available actions.')
        return 'break'
    def toggle_media_date(self):
        self.media_sort.set('Oldest first' if self.media_sort.get()=='Newest first' else 'Newest first'); self.filter_media()
    def media_open_row(self,event):
        row=self.clicked_row(self.media_tree,event)
        if row: self.open_media(self.media_filtered[int(row)])
        return 'break'
    def media_menu(self,event):
        row=self.clicked_row(self.media_tree,event)
        if not row: return
        name=self.media_filtered[int(row)]
        items=[('Open full size / Play',lambda:self.open_media(name)),('Open file location',lambda:self.open_media_location(name)),('',None),('Copy full file path',lambda:self.copy_full_media_path(name)),('Copy archive path',lambda:self.copy_text(name)),('Copy filename',lambda:self.copy_text(PurePosixPath(name).name)),('',None),('Save a copy',lambda:self.save_media(name))]
        self.popup(event,items); return 'break'
    def read_text(self,n):
        text=self.archive.read(n).decode('utf-8-sig',errors='replace')
        if n.lower().endswith(('.html','.htm')):
            parser=PlainHTML(); parser.feed(text); return '\n'.join(s.strip() for s in ''.join(parser.parts).splitlines() if s.strip())
        return text
    def render_files(self):
        self.files_tree.delete(*self.files_tree.get_children()); self.file_matches=[]; self.settext(self.file_detail,''); q=self.files_query.get().casefold()
        if self.archive:
            self.file_matches=sorted(n for n in self.archive.files if q in n.casefold());
            for i,n in enumerate(self.file_matches[:5000]): self.files_tree.insert('','end',iid=str(i),values=(n,f'{self.archive.files[n][2]/1024**2:.2f}'))
        self.file_count.config(text=f'{min(5000,len(self.file_matches))} / {len(self.file_matches)} files • narrow your search for large archives')
    def selected_file(self):
        s=self.files_tree.selection(); return self.file_matches[int(s[0])] if s else None
    def preview_file(self,e=None):
        n=self.selected_file()
        if not n or not self.archive: return
        try:
            ext=Path(n).suffix.lower()
            if ext=='.json': text=json.dumps(self.archive.obj(n),ensure_ascii=False,indent=2)
            elif ext in TEXT_EXT: text=self.read_text(n)
            else: text=f'{n}\n\nSize: {self.archive.files[n][2]} bytes.\nOpen media in the default player.'
            self.settext(self.file_detail,text[:500000]+('\n\n[Preview truncated; original remains unchanged.]' if len(text)>500000 else ''))
        except Exception as e: self.settext(self.file_detail,str(e))
    def copy_media(self,n,target):
        if not self.archive or n not in self.archive.files or Path(n).suffix.lower() not in MEDIA: raise ValueError('Select a supported media file.')
        if self.archive.files[n][2]>MAX_MEDIA: raise ValueError('Media exceeds the 1 GB limit.')
        with self.archive.open(n) as src, open(target,'wb') as out:
            total=0
            while True:
                b=src.read(1024**2)
                if not b: break
                total+=len(b)
                if total>MAX_MEDIA: raise ValueError('1 GB limit exceeded.')
                out.write(b)
    def temporary_media_path(self,n):
        """Materialize one file, with a recognizable safe basename, under the private temp root."""
        p=self.temporary_files.get(n)
        if p and p.is_file(): return p
        name=PurePosixPath(n).name
        # Archive filenames may contain characters or reserved names invalid on Windows.
        name=re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).rstrip(' .')
        suffix=Path(n).suffix.lower()
        if not name or Path(name).suffix.lower()!=suffix or len(name.encode('utf-8'))>180:
            name='media'+suffix
        if re.fullmatch(r'(?i:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])',name.split('.')[0]):
            name='_'+name
        directory=Path(tempfile.mkdtemp(prefix='media_',dir=self.temp.name))
        p=directory/name
        try: self.copy_media(n,p)
        except Exception:
            shutil.rmtree(directory,ignore_errors=True); raise
        self.temporary_files[n]=p
        return p
    def media_location_path(self,n):
        if not self.archive or n not in self.archive.files or Path(n).suffix.lower() not in MEDIA:
            raise ValueError('Select a supported media file.')
        z,p,_=self.archive.files[n]
        if z is not None: return self.temporary_media_path(n)
        original=p.resolve(strict=True)
        if not original.is_file() or not any(root.is_dir() and original.is_relative_to(root.resolve()) for root in self.archive.paths):
            raise ValueError('The original file is no longer available inside the export folder.')
        return original
    def open_media_location(self,n):
        try:
            p=self.media_location_path(n)
            if sys.platform=='win32':
                # Explorer expects /select,"path", including quotes for spaces.
                subprocess.Popen(f'explorer.exe /select,"{p}"')
            elif sys.platform=='darwin': subprocess.Popen(['open','-R',str(p)])
            else: subprocess.Popen(['xdg-open',str(p.parent)])
            self.global_status.config(text='Opened file location.' if sys.platform in ('win32','darwin') else 'Opened containing folder.')
        except Exception as e: messagebox.showerror('Could not open file location',str(e),parent=self)
    def copy_full_media_path(self,n):
        try:
            p=self.media_location_path(n); self.copy_text(str(p))
            if self.archive.files[n][0] is not None:
                self.global_status.config(text='Copied temporary file path. Valid while this archive is open.')
        except Exception as e: messagebox.showerror('Could not copy file path',str(e),parent=self)
    def open_media(self,n):
        if not n or not self.archive or n not in self.archive.files or Path(n).suffix.lower() not in MEDIA: return
        try:
            p=self.temporary_media_path(n)
            if sys.platform=='win32': os.startfile(str(p))
            elif sys.platform=='darwin': subprocess.Popen(['open',str(p)])
            else: subprocess.Popen(['xdg-open',str(p)])
        except Exception as e: messagebox.showerror('Could not open media',str(e),parent=self)
    def save_media(self,n):
        if not n or not self.archive: return
        target=filedialog.asksaveasfilename(parent=self,initialfile=PurePosixPath(n).name,defaultextension=Path(n).suffix)
        if not target: return
        tmp=None
        try:
            fd,name=tempfile.mkstemp(dir=Path(target).parent); os.close(fd); tmp=Path(name); self.copy_media(n,tmp); os.replace(tmp,target)
        except Exception as e: messagebox.showerror('Could not save media',str(e),parent=self)
        finally:
            if tmp: tmp.unlink(missing_ok=True)
    def on_close(self):
        if self.archive: self.archive.close()
        try: self.temp.cleanup()
        except OSError: pass
        self.destroy()

if __name__=='__main__': Analyzer().mainloop()
