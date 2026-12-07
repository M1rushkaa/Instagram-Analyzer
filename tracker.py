"""Offline Instagram follower tracker, Python standard library only."""
import csv
import json
import os
import re
import sys
import tempfile
import zipfile
from collections import defaultdict
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse, unquote
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

APP = 'Instagram Follower Tracker'
BG, PANEL, CARD, TEXT, MUTED, ACCENT, BORDER = '#14121b', '#1d1927', '#272236', '#f4efff', '#b6adc7', '#8b5cf6', '#39314a'
MAX_FILE = 64 * 1024 * 1024
FILE_RE = re.compile(r'^(followers|following)(?:_(\d+))?\.(json|html)$', re.I)
USER_RE = re.compile(r'^[A-Za-z0-9._]{1,30}$')
DATA_PATH = Path(os.environ.get('LOCALAPPDATA') or Path.home() / '.local' / 'share') / 'InstagramFollowerTracker' / 'history.json'


def clean_user(value):
    if not isinstance(value, str):
        return None
    value = value.strip().lstrip('@')
    return value.lower() if USER_RE.fullmatch(value) else None


def user_from_url(value):
    if not isinstance(value, str):
        return None
    try:
        url = urlparse(value)
        if url.scheme not in ('http', 'https') or url.hostname not in ('instagram.com', 'www.instagram.com'):
            return None
        parts = [unquote(x) for x in url.path.split('/') if x]
        if len(parts) == 2 and parts[0] == '_u':
            parts = parts[1:]
        if len(parts) != 1 or parts[0].lower() in {'accounts', 'explore', 'reels', 'direct', 'p', 'stories', 'about', 'developer', 'legal'}:
            return None
        return clean_user(parts[0])
    except ValueError:
        return None


def parse_json(raw, kind):
    obj = json.loads(raw.decode('utf-8-sig'))
    if isinstance(obj, dict):
        key = 'relationships_following' if kind == 'following' else 'relationships_followers'
        if key not in obj:
            raise ValueError(f'Missing expected key {key}.')
        obj = obj[key]
    if not isinstance(obj, list):
        raise ValueError('Unexpected JSON structure.')
    users = set()
    for entry in obj:
        if not isinstance(entry, dict):
            raise ValueError('Invalid JSON record.')
        found = set()
        for item in entry.get('string_list_data', []) or []:
            if isinstance(item, dict):
                user = clean_user(item.get('value')) or user_from_url(item.get('href'))
                if user:
                    found.add(user)
        if not found:
            user = clean_user(entry.get('title'))
            if user:
                found.add(user)
        if not found:
            raise ValueError('A record has no recognizable username. Import stopped.')
        users.update(found)
    return users


class IGHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.users = set()
        self.title_parts = []
        self.in_title = False
    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            user = user_from_url(dict(attrs).get('href'))
            if user:
                self.users.add(user)
        if tag == 'title':
            self.in_title = True
    def handle_endtag(self, tag):
        if tag == 'title':
            self.in_title = False
    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)


def parse_html(raw, kind):
    parser = IGHTML()
    parser.feed(raw.decode('utf-8-sig'))
    parser.close()
    if not parser.users:
        raise ValueError('No usernames found in HTML. If the list is truly empty, use a JSON export; it is more reliable.')
    return parser.users


def choose_files(names):
    groups = defaultdict(lambda: defaultdict(list))
    for name in names:
        p = PurePosixPath(name.replace('\\', '/'))
        m = FILE_RE.fullmatch(p.name)
        if m:
            kind, number, ext = m.groups()
            groups[(str(p.parent), ext.lower())][kind.lower()].append((int(number) if number else None, name))
    complete = [(key, g) for key, g in groups.items() if 'followers' in g and 'following' in g]
    if not complete:
        raise ValueError('Both follower and following lists must be in the same folder and format. Select the full ZIP or folder containing both lists.')
    if len(complete) > 1:
        json_groups = [item for item in complete if item[0][1] == 'json']
        if len(json_groups) == 1 and len({key[0] for key, _ in complete}) == 1:
            complete = json_groups
        else:
            raise ValueError('The export contains multiple pairs of lists. Select a folder for one account and one export only.')
    (_, ext), group = complete[0]
    for kind, entries in group.items():
        numbers = [n for n, _ in entries]
        if None in numbers:
            if len(numbers) != 1:
                raise ValueError(f'Ambiguous {kind} files.')
        elif sorted(numbers) != list(range(1, len(numbers) + 1)):
            raise ValueError(f'A numbered part of the {kind} list is missing or duplicated.')
    return ext, group


def read_export(path):
    path = Path(path)
    if path.is_dir():
        names = [p.relative_to(path).as_posix() for p in path.rglob('*') if p.is_file() and FILE_RE.fullmatch(p.name)]
        def read(name):
            p = path / name
            if p.stat().st_size > MAX_FILE:
                raise ValueError('List file is too large.')
            return p.read_bytes()
        return load_lists(names, read)
    with zipfile.ZipFile(path) as z:
        names = [i.filename for i in z.infolist() if not i.is_dir()]
        def read(name):
            info = z.getinfo(name)
            if info.file_size > MAX_FILE:
                raise ValueError('List file is too large.')
            return z.read(info)
        return load_lists(names, read)


def load_lists(names, reader):
    ext, group = choose_files(names)
    parse = parse_json if ext == 'json' else parse_html
    result = {}
    for kind in ('followers', 'following'):
        result[kind] = set()
        for _, name in group[kind]:
            try:
                result[kind].update(parse(reader(name), kind))
            except (ValueError, TypeError, UnicodeError) as exc:
                raise ValueError(f'{PurePosixPath(name).name}: {exc}') from exc
    return result


def snapshot(data):
    return {'imported_at': datetime.now().astimezone().isoformat(timespec='seconds'),
            'followers': sorted(data['followers']), 'following': sorted(data['following'])}


def save_history(history, path=DATA_PATH):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            json.dump({'version': 1, 'snapshots': history}, f, ensure_ascii=False)
        os.replace(tmp, path)
    finally:
        if tmp is not None and tmp.exists():
            tmp.unlink()


def load_history(path=DATA_PATH):
    if not path.exists():
        return []
    obj = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(obj, dict) or obj.get('version') != 1 or not isinstance(obj.get('snapshots'), list):
        raise ValueError('Unknown history format.')
    for s in obj['snapshots']:
        datetime.fromisoformat(s['imported_at'])
        for kind in ('followers', 'following'):
            if not isinstance(s[kind], list) or any(clean_user(u) != u or not isinstance(u, str) for u in s[kind]):
                raise ValueError('Invalid list in history.')
    return obj['snapshots']


def compute(current, previous=None):
    f, g = set(current['followers']), set(current['following'])
    return {'followers': f, 'following': g, 'not_back': g-f, 'not_you': f-g, 'mutual': f&g,
            'lost': None if previous is None else set(previous['followers'])-f,
            'new': None if previous is None else f-set(previous['followers']),
            'unfollowed': None if previous is None else set(previous['following'])-g,
            'new_following': None if previous is None else g-set(previous['following'])}


CATEGORIES = [('not_back', 'Not following me back'), ('not_you', 'I do not follow back'), ('mutual', 'Mutual follows'),
              ('followers', 'My followers'), ('following', 'Following'), ('lost', 'Lost followers'), ('new', 'New followers'), ('unfollowed', 'Accounts I unfollowed'), ('new_following', 'New accounts I follow')]


class Tracker(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP)
        self.geometry('1080x720')
        self.minsize(900, 650)
        self.configure(bg=BG)
        self.history = []
        self.current_index = -1
        self.results = {}
        self.category = 'not_back'
        self.history_ok = True
        self.style_ui()
        self.build_ui()
        try:
            self.history = load_history()
        except Exception as exc:
            self.history_ok = False
            messagebox.showerror('Could not load history', f'The original file will not be overwritten.\n{DATA_PATH}\n\n{exc}', parent=self)
        self.refresh_history()

    def style_ui(self):
        self.option_add('*Font', ('Segoe UI', 10))
        s = ttk.Style(self)
        s.theme_use('clam')
        s.configure('TButton', background=CARD, foreground=TEXT, borderwidth=0, padding=(12, 8), font=('Segoe UI', 10))
        s.map('TButton', background=[('active', BORDER), ('disabled', PANEL)], foreground=[('disabled', MUTED)])
        s.configure('Accent.TButton', background=ACCENT, foreground='white', font=('Segoe UI', 10, 'bold'))
        s.map('Accent.TButton', background=[('active', '#7648df'), ('disabled', PANEL)])
        s.configure('TCombobox', fieldbackground=CARD, background=CARD, foreground=TEXT, arrowcolor=TEXT, bordercolor=BORDER, padding=6)
        s.map('TCombobox', fieldbackground=[('readonly', CARD)], foreground=[('readonly', TEXT)], selectbackground=[('readonly', CARD)], selectforeground=[('readonly', TEXT)])
        self.option_add('*TCombobox*Listbox.background', CARD)
        self.option_add('*TCombobox*Listbox.foreground', TEXT)
        s.configure('Treeview', background=PANEL, fieldbackground=PANEL, foreground=TEXT, borderwidth=0, rowheight=31, font=('Segoe UI', 11))
        s.map('Treeview', background=[('selected', '#5c3896')], foreground=[('selected', 'white')])
        s.configure('Treeview.Heading', background=CARD, foreground=MUTED, relief='flat', padding=8, font=('Segoe UI', 10, 'bold'))
        s.map('Treeview.Heading', background=[('active', CARD)])
        s.configure('Vertical.TScrollbar', background=BORDER, troughcolor=PANEL, arrowcolor=MUTED, bordercolor=PANEL)

    def label(self, parent, text='', size=10, color=TEXT, bg=BG, bold=False, **kw):
        return tk.Label(parent, text=text, bg=bg, fg=color, font=('Segoe UI', size, 'bold' if bold else 'normal'), **kw)

    def build_ui(self):
        host = getattr(self, "follower_host", self)
        head = tk.Frame(host, bg=BG)
        head.pack(fill='x', padx=24, pady=(18, 12))
        left = tk.Frame(head, bg=BG); left.pack(side='left')
        self.label(left, APP, 22, bold=True).pack(anchor='w')
        self.label(left, 'OFFLINE  /  YOUR DATA STAYS ON YOUR PC', 9, MUTED).pack(anchor='w', pady=(3,0))
        buttons = tk.Frame(head, bg=BG); buttons.pack(side='right')
        ttk.Button(buttons, text='Import ZIP', style='Accent.TButton', command=self.import_zip).pack(side='left', padx=(0,8))
        ttk.Button(buttons, text='Folder', command=self.import_folder).pack(side='left')
        stats = tk.Frame(host, bg=BG); stats.pack(fill='x', padx=24, pady=(0,12))
        self.stat_values = {}
        for i, (key, name) in enumerate([('followers','Followers'), ('following','Following'), ('not_back','Not following back'), ('mutual','Mutual')]):
            stats.columnconfigure(i, weight=1, uniform='stats')
            card = tk.Frame(stats, bg=CARD, padx=14, pady=10); card.grid(row=0,column=i,sticky='nsew',padx=(0 if i==0 else 6,0 if i==3 else 6))
            self.label(card,name,10,MUTED,CARD).pack(anchor='w')
            v = self.label(card,'—',23,TEXT,CARD,True); v.pack(anchor='w'); self.stat_values[key]=v
        history_bar = tk.Frame(host, bg=BG); history_bar.pack(fill='x', padx=24, pady=(0,12))
        self.label(history_bar,'Import history',10,MUTED).pack(side='left',padx=(0,9))
        self.history_combo = ttk.Combobox(history_bar,state='readonly',width=30)
        self.history_combo.pack(side='left'); self.history_combo.bind('<<ComboboxSelected>>', self.choose_history)
        ttk.Button(history_bar,text='Clear history',command=self.clear_history).pack(side='right')
        self.compare_label = self.label(history_bar,'',9,MUTED); self.compare_label.pack(side='left',padx=10)
        self.status=self.label(host,'Ready to import.',10,MUTED,anchor='w'); self.status.pack(side='bottom',fill='x',padx=24,pady=(0,10))
        body = tk.Frame(host,bg=BG); body.pack(fill='both',expand=True,padx=24,pady=(0,12))
        nav = tk.Frame(body,bg=PANEL,padx=8,pady=8,width=238); nav.pack(side='left',fill='y',padx=(0,12)); nav.pack_propagate(False)
        self.label(nav,'LISTS',9,MUTED,PANEL,True).pack(anchor='w',padx=8,pady=(5,8))
        self.nav_buttons = {}
        for key,name in CATEGORIES:
            b = tk.Button(nav,text=name,anchor='w',bg=PANEL,fg=TEXT,activebackground=BORDER,activeforeground=TEXT,relief='flat',bd=0,highlightthickness=0,padx=10,pady=7,cursor='hand2',command=lambda k=key:self.select_category(k))
            b.pack(fill='x',pady=2); self.nav_buttons[key]=b
        self.label(nav,'Compare exports from\none account only.',9,MUTED,PANEL,justify='left').pack(side='bottom',anchor='w',padx=8,pady=6)
        main = tk.Frame(body,bg=PANEL,padx=14,pady=12); main.pack(side='left',fill='both',expand=True)
        self.list_title = self.label(main,'',16,TEXT,PANEL,True); self.list_title.pack(anchor='w')
        self.hint = self.label(main,'',10,MUTED,PANEL,anchor='w',justify='left',wraplength=550); self.hint.pack(fill='x',pady=(3,8))
        bar = tk.Frame(main,bg=PANEL); bar.pack(fill='x',pady=(0,8))
        self.label(bar,'Search:',10,MUTED,PANEL).pack(side='left',padx=(0,8))
        self.search_var = tk.StringVar()
        self.search_var.trace_add('write',lambda *_: self.render_rows())
        self.search = tk.Entry(bar,textvariable=self.search_var,bg=CARD,fg=TEXT,insertbackground=TEXT,relief='flat',highlightthickness=1,highlightbackground=BORDER,highlightcolor=ACCENT)
        self.search.pack(side='left',fill='x',expand=True,ipady=7)
        self.count_label = self.label(bar,'',10,MUTED,PANEL); self.count_label.pack(side='right',padx=(10,0))
        actions=tk.Frame(main,bg=PANEL); actions.pack(side='bottom',fill='x',pady=(9,0))
        ttk.Button(actions,text='Copy selected',command=self.copy_selected).pack(side='left')
        ttk.Button(actions,text='Save displayed CSV',command=self.export_csv).pack(side='right')
        tree_frame = tk.Frame(main,bg=PANEL); tree_frame.pack(fill='both',expand=True)
        self.tree=ttk.Treeview(tree_frame,columns=('number','user'),show='headings',selectmode='extended')
        self.tree.heading('number',text='#'); self.tree.column('number',width=54,minwidth=45,stretch=False,anchor='center')
        self.tree.heading('user',text='Username'); self.tree.column('user',width=320,anchor='w')
        scroll=ttk.Scrollbar(tree_frame,orient='vertical',command=self.tree.yview); self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left',fill='both',expand=True); scroll.pack(side='right',fill='y')
        self.tree.bind('<Control-c>',lambda _: self.copy_selected())

    def import_zip(self):
        p=filedialog.askopenfilename(parent=self,title='Select Instagram ZIP export',filetypes=[('ZIP archive','*.zip')]);
        if p: self.import_path(p)

    def import_folder(self):
        p=filedialog.askdirectory(parent=self,title='Select extracted export or followers_and_following folder');
        if p: self.import_path(p)

    def import_path(self,p):
        if not self.history_ok:
            messagebox.showerror('Import blocked','Repair the corrupted history first, or back it up and clear it in the app.',parent=self); return
        self.configure(cursor='watch'); self.update_idletasks()
        try:
            data=read_export(p)
            if self.history:
                old=self.history[-1]
                if not messagebox.askyesno('New import',f'New export: {len(data["followers"])} followers, {len(data["following"])} following.\nLast import: {len(old["followers"])} / {len(old["following"])}.\n\nIs this a newer, complete export of the same account?',parent=self): return
            new_history=self.history+[snapshot(data)]
            save_history(new_history)
            self.history=new_history
            self.refresh_history()
            self.status.config(text='Import successful. History saved locally.')
        except Exception as exc:
            messagebox.showerror('Import failed',str(exc),parent=self)
            self.status.config(text='Import failed. Previous data remains unchanged.')
        finally: self.configure(cursor='')

    def date_label(self,s):
        return datetime.fromisoformat(s['imported_at']).astimezone().strftime('%d.%m.%Y %H:%M:%S')

    def refresh_history(self):
        self.history_combo['values']=[f'{i+1}.  {self.date_label(s)}' for i,s in enumerate(self.history)]
        if self.history:
            self.history_combo.current(len(self.history)-1); self.choose_history()
        else:
            self.history_combo.set('No imports yet'); self.current_index=-1; self.results={}; self.update_results()

    def choose_history(self,event=None):
        i=self.history_combo.current()
        if i<0: return
        self.current_index=i
        self.results=compute(self.history[i],self.history[i-1] if i>0 else None)
        self.update_results()

    def update_results(self):
        for key,v in self.stat_values.items(): v.config(text=str(len(self.results[key])) if key in self.results else '—')
        self.compare_label.config(text=f'Compared with import no. {self.current_index}' if self.current_index>0 else 'No earlier comparison')
        self.select_category(self.category)

    def select_category(self,key):
        self.category=key
        for k,name in CATEGORIES:
            data=self.results.get(k)
            self.nav_buttons[k].config(text=f'{name}  ({len(data) if data is not None else "—"})',bg='#49316e' if k==key else PANEL)
        self.list_title.config(text=dict(CATEGORIES)[key])
        hints={'not_back':'Accounts you follow that do not follow you back.', 'not_you':'Your followers whom you do not follow back.', 'mutual':'Accounts you follow that also follow you.', 'followers':'All followers in the selected export.', 'following':'All accounts you follow in the selected export.', 'lost':'Accounts present in the previous import but missing now.', 'new':'Accounts added since the previous import.', 'unfollowed':'Accounts missing from the following list since the previous import.', 'new_following':'Accounts added to your following list.'}
        if not self.results: text='Start by importing a ZIP file or extracted folder.'
        elif self.results.get(key) is None: text='Comparison requires at least two exports from different dates.'
        else: text=hints[key]
        self.hint.config(text=text); self.render_rows()

    def filtered(self):
        q=self.search_var.get().strip().lower().lstrip('@')
        return sorted(u for u in (self.results.get(self.category) or set()) if q in u)

    def render_rows(self):
        if not hasattr(self,'tree'): return
        self.tree.delete(*self.tree.get_children())
        rows=self.filtered()
        for i,u in enumerate(rows,1): self.tree.insert('', 'end',values=(i,u))
        self.count_label.config(text=f'{len(rows)} accounts')

    def copy_selected(self):
        selected=self.tree.selection()
        if not selected: self.status.config(text='Select accounts in the list first.'); return
        names=[str(self.tree.set(i,'user')) for i in selected]
        self.clipboard_clear(); self.clipboard_append('\n'.join(names)); self.status.config(text=f'Copied: {len(names)} accounts.')

    def export_csv(self):
        if self.results.get(self.category) is None:
            self.status.config(text='No data available to export yet.'); return
        p=filedialog.asksaveasfilename(parent=self,defaultextension='.csv',initialfile=self.category+'.csv',filetypes=[('CSV','*.csv')])
        if not p: return
        try:
            with open(p,'w',encoding='utf-8-sig',newline='') as f:
                w=csv.writer(f,delimiter=';'); w.writerow(['username']); w.writerows([[u] for u in self.filtered()])
            self.status.config(text='CSV saved.')
        except OSError as exc: messagebox.showerror('Could not save CSV',str(exc),parent=self)

    def clear_history(self):
        if not messagebox.askyesno('Clear history',f'Delete all local imports?\n\n{DATA_PATH}\n\nOriginal Instagram exports will not be deleted.',parent=self): return
        try:
            DATA_PATH.unlink(missing_ok=True); self.history=[]; self.history_ok=True; self.refresh_history(); self.status.config(text='Local history cleared.')
        except OSError as exc: messagebox.showerror('Could not clear history',str(exc),parent=self)


if __name__ == '__main__':
    Tracker().mainloop()
