#!/usr/bin/env python3
"""LiMac Spaces recovery R1 for GNOME 50 / Wayland. No sudo or automatic logout.
Usage: python3 limac-recovery.py [--status | --undo | --self-test] [--no-guard]
"""
import argparse, ast, io, json, os, re, shutil, stat, subprocess, sys, tempfile, urllib.request, zipfile
from pathlib import Path, PurePosixPath
import xml.etree.ElementTree as ET
from datetime import datetime

STS='screentospace@dilzhan.dev'
GUARD='limac-overview-guard@local'
BAD={'limac-spaces@local','nonlinear-animation@nbgroup','three-finger-drag@local'}
VISUAL={'user-theme@gnome-shell-extensions.gcampax.github.com','blur-my-shell@aunetx','flourish@orsso.github.io','tahoe-desktop-controls@local','hidetopbar@mathieu.bidon.ca','ding@rastersoft.com','snapd-prompting@canonical.com','snapd-search-provider@canonical.com','tiling-assistant@ubuntu.com','ubuntu-appindicators@ubuntu.com','ubuntu-dock@ubuntu.com','web-search-provider@ubuntu.com','wack-lockscreen-clock@rinzler69-wastaken.github.com'}
URLS=[f'https://extensions.gnome.org/download-extension/{STS}.shell-extension.zip?version_tag=71156','https://extensions.gnome.org/review/download/71156.shell-extension.zip']
SCHEMA='org.gnome.shell.extensions.screentospace'
PATH='/org/gnome/shell/extensions/screentospace/'
DATA=Path(os.environ.get('XDG_DATA_HOME',Path.home()/'.local/share'))/'gnome-shell/extensions'
STATE=Path(os.environ.get('XDG_STATE_HOME',Path.home()/'.local/state'))/'limac-recovery-r1'
GLOBAL=[('org.gnome.mutter','dynamic-workspaces','true'),('org.gnome.desktop.interface','enable-animations','true'),('org.gnome.shell.app-switcher','current-workspace-only','false'),('org.gnome.shell.window-switcher','current-workspace-only','false'),('org.gnome.desktop.wm.keybindings','switch-applications',"['<Super>Tab']"),('org.gnome.desktop.wm.keybindings','switch-applications-backward',"['<Shift><Super>Tab']"),('org.gnome.desktop.wm.keybindings','switch-windows',"['<Alt>Tab']"),('org.gnome.desktop.wm.keybindings','switch-windows-backward',"['<Shift><Alt>Tab']")]
SHELL='org.gnome.shell'
GUARD_JS='''// SPDX-License-Identifier: GPL-2.0-or-later
// LiMac: narrow recovery for invalid Overview state changes.
// Related upstream approach: https://github.com/lostinfuture/overview-gesture-guard
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
export function makeGuard(original) {
    return function (...args) {
        try { return original.apply(this, args); }
        catch (error) {
            // Match only the exact state-machine exception, not unrelated bugs.
            const message = String(error.message ?? error);
            if (!/^Invalid overview shown transition from (HIDDEN|HIDING|SHOWING|SHOWN) to (HIDDEN|HIDING|SHOWING|SHOWN)$/.test(message))
                throw error;
            console.debug('LiMac Overview guard: ' + message);
        }
    };
}
export default class LiMacOverviewGuard extends Extension {
    enable() {
        const overview = Main.overview;
        if (typeof overview?._changeShownState !== 'function') {
            console.warn('LiMac Overview guard: unsupported overview API');
            return;
        }
        if (this._wrapper) return;
        this._overview = overview;
        this._original = overview._changeShownState;
        this._wrapper = makeGuard(this._original);
        overview._changeShownState = this._wrapper;
    }
    disable() {
        if (this._overview && this._overview._changeShownState === this._wrapper)
            this._overview._changeShownState = this._original;
        this._overview = this._original = this._wrapper = null;
    }
}
'''

def run(*args, check=True, input=None):
    try:
        p=subprocess.run(args,text=True,input=input,capture_output=True,timeout=20)
    except subprocess.TimeoutExpired:
        if check: raise
        print('Warning: command timed out:', ' '.join(args),file=sys.stderr)
        return ''
    if check and p.returncode: raise RuntimeError(f'{" ".join(args)}: {p.stderr.strip() or p.stdout.strip()}')
    return p.stdout.strip()
def get(s,k): return run('gsettings','get',s,k)
def setval(s,k,v):
    run('gsettings','set',s,k,v)
    actual=get(s,k)
    if actual != v and not (v.startswith(('[','@as ')) and parse_list(actual)==parse_list(v)):
        raise RuntimeError(f'Setting did not stick: {s} {k}: {actual}')
def parse_list(value):
    v=ast.literal_eval(value.removeprefix('@as '))
    if not isinstance(v,list) or not all(isinstance(x,str) for x in v): raise ValueError('Not a string array')
    return v

def arrays(enabled,disabled,installed,guard=True):
    add=(VISUAL & installed)|{STS}|({GUARD} if guard else set())
    remove=BAD|({GUARD} if not guard else set())
    e=list(dict.fromkeys([x for x in enabled if x not in remove]+sorted(add)))
    d=list(dict.fromkeys([x for x in disabled if x not in add]+sorted(remove & installed)))
    return e,d

def unpack(data,dest):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos=z.infolist()
        if sum(i.file_size for i in infos)>30_000_000 or len(infos)>1000: raise ValueError('Unexpected archive size')
        for i in infos:
            p=PurePosixPath(i.filename)
            if p.is_absolute() or '..' in p.parts or '\\' in i.filename or stat.S_ISLNK(i.external_attr>>16): raise ValueError('Unsafe archive entry')
        z.extractall(dest)
    m=json.loads((dest/'metadata.json').read_text())
    if m.get('uuid')!=STS or str(m.get('version'))!='15' or '50' not in m.get('shell-version',[]): raise ValueError('Not official ScreenToSpace v15 for GNOME 50')
    for name in ('extension.js','eventHandler.js','windowPlacement.js','workspaceManager.js','windowFilter.js','prefs.js','constants.js',f'schemas/{SCHEMA}.gschema.xml'):
        p=dest/name
        if not p.is_file() or not p.stat().st_size: raise ValueError(f'Missing source: {name}')
        if name.endswith('.js') and 'LiMac Spaces v2 patch' in p.read_text(): raise ValueError('Unexpected patched source')
    return m

def download(dest):
    errors=[]
    for url in URLS:
        try:
            req=urllib.request.Request(url,headers={'User-Agent':'LiMac-Recovery/1.0'})
            with urllib.request.urlopen(req,timeout=25) as r: data=r.read(10_000_001)
            if len(data)>10_000_000: raise ValueError('Archive too large')
            unpack(data,dest)
            print('Validated official ScreenToSpace v15 archive.')
            return
        except Exception as e:
            errors.append(str(e)); shutil.rmtree(dest,ignore_errors=True); dest.mkdir()
    raise RuntimeError('Could not obtain official v15; no changes made. '+ '; '.join(errors))

def configure_extension(folder):
    xml=ET.parse(folder/'schemas'/f'{SCHEMA}.gschema.xml')
    schema=next(s for s in xml.findall('schema') if s.get('id')==SCHEMA)
    if schema.get('path')!=PATH: raise ValueError('Unexpected settings path')
    keys={k.get('name'):k for k in schema.findall('key')}
    # The official v15 defaults select Both; explicit adjacent toggle if it is identifiable.
    adjacent=[n for n,k in keys.items() if k.get('type')=='b' and ('adjacent' in n or 'next-to-current' in n or 'after-current' in n or 'next to current workspace' in (k.findtext('summary') or '').lower())]
    print('ScreenToSpace schema keys:',', '.join(keys))
    return adjacent

def installed_ids():
    out=set()
    for root in [DATA,Path('/usr/share/gnome-shell/extensions'),Path('/usr/local/share/gnome-shell/extensions')]:
        if root.is_dir(): out.update(p.name for p in root.iterdir() if p.is_dir() and (p/'metadata.json').is_file())
    return out

def snapshot():
    STATE.mkdir(parents=True,exist_ok=True)
    b=Path(tempfile.mkdtemp(prefix='backup-',dir=STATE))
    settings={(s,k):get(s,k) for s,k,_ in GLOBAL}
    for k in ('enabled-extensions','disabled-extensions','disable-user-extensions'): settings[SHELL,k]=get(SHELL,k)
    (b/'settings.json').write_text(json.dumps([[s,k,v] for (s,k),v in settings.items()],indent=2))
    (b/'screen.dconf').write_text(run('dconf','dump',PATH)+'\n')
    for uuid in (STS,GUARD):
        if (DATA/uuid).exists(): shutil.copytree(DATA/uuid,b/uuid,symlinks=True)
    (b/'complete').touch()
    return b,settings

def replace(src,dest):
    # Stage the complete tree on the same filesystem before replacing it.
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.limac-stage-',dir=dest.parent) as tmp:
        staged=Path(tmp)/'new'; shutil.copytree(src,staged,symlinks=True)
        old=Path(tmp)/'old'
        if dest.exists(): dest.rename(old)
        try: staged.rename(dest)
        except BaseException:
            if old.exists(): old.rename(dest)
            raise

def restore(b):
    if not (b/'complete').is_file(): raise RuntimeError('Incomplete backup')
    # Disable only affected extensions while replacing files. Actual reload occurs at next login.
    for uuid in (STS,GUARD):
        run('gnome-extensions','disable',uuid,check=False)
        if (b/uuid).is_dir(): replace(b/uuid,DATA/uuid)
        elif (DATA/uuid).is_dir(): shutil.rmtree(DATA/uuid)
    run('dconf','reset','-f',PATH)
    run('dconf','load',PATH,input=(b/'screen.dconf').read_text())
    for s,k,v in json.loads((b/'settings.json').read_text()): setval(s,k,v)
    print('Restored backup:',b,'— log out and back in.')

def install(no_guard=False, archive=None):
    if os.geteuid()==0: raise RuntimeError('Run as your desktop user, not sudo.')
    if not re.search(r'\b50(?:\.|\b)',run('gnome-shell','--version')): raise RuntimeError('Designed for GNOME 50 only.')
    if os.environ.get('XDG_SESSION_TYPE')!='wayland': raise RuntimeError('Run inside your GNOME Wayland session.')
    for tool in ('gsettings','dconf','gnome-extensions','glib-compile-schemas'):
        if not shutil.which(tool): raise RuntimeError('Missing dependency: '+tool)
    with tempfile.TemporaryDirectory(prefix='limac-recovery-') as tmp:
        src=Path(tmp)/'screen'; src.mkdir()
        if archive: unpack(Path(archive).read_bytes(),src)
        else: download(src)
        adj=configure_extension(src)
        run('glib-compile-schemas','--strict',str(src/'schemas'))
        g=Path(tmp)/'guard';g.mkdir()
        (g/'extension.js').write_text(GUARD_JS)
        (g/'metadata.json').write_text(json.dumps({'uuid':GUARD,'name':'LiMac Overview Guard','description':'Narrow GNOME 50 overview transition recovery','shell-version':['50'],'version':1},indent=2))
        b,settings=snapshot();print('Backup:',b,flush=True)
        (STATE/'last-backup').write_text(str(b))
        try:
            for uuid in sorted(BAD|{STS,GUARD}): run('gnome-extensions','disable',uuid,check=False)
            replace(src,DATA/STS)
            if not no_guard: replace(g,DATA/GUARD)
            run('dconf','reset','-f',PATH)
            for k in adj:
                run('gsettings','--schemadir',str(DATA/STS/'schemas'),'set',SCHEMA,k,'true')
            if not adj: print('Note: set Place next to current workspace in ScreenToSpace preferences if desired.')
            for s,k,v in GLOBAL: setval(s,k,v)
            e,d=arrays(parse_list(settings[SHELL,'enabled-extensions']),parse_list(settings[SHELL,'disabled-extensions']),installed_ids(),not no_guard)
            setval(SHELL,'disabled-extensions',repr(d));setval(SHELL,'enabled-extensions',repr(e));setval(SHELL,'disable-user-extensions','false')
            print('Recovery staged successfully. Save your work, then log out and log back in. Do not test before relogging.')
        except BaseException:
            print('Install interrupted; attempting automatic rollback.',file=sys.stderr)
            restore(b);raise

def status():
    print(run('gnome-shell','--version')); print('Session:',os.environ.get('XDG_SESSION_TYPE'))
    for s,k,_ in GLOBAL: print(s,k,get(s,k))
    print('Master extension switch:',get(SHELL,'disable-user-extensions'))
    for uuid in (STS,GUARD):
        print(run('gnome-extensions','info',uuid,check=False))
    p=DATA/STS/'schemas'
    if p.is_dir(): print(run('gsettings','--schemadir',str(p),'list-recursively',SCHEMA,check=False))
    print('Enabled extensions:\n'+run('gnome-extensions','list','--enabled'))
    if shutil.which('journalctl'):
        logs=run('journalctl','--user','-b','--since','5 minutes ago','--no-pager',check=False)
        print('Recent relevant logs:\n'+'\n'.join(l for l in logs.splitlines() if re.search('Invalid overview|LiMac Overview|screentospace|JS ERROR',l,re.I))[-8000:])

def self_test():
    import unittest
    class T(unittest.TestCase):
        def fixture(self, extra=None, meta=None, missing=None):
            buf=io.BytesIO()
            with zipfile.ZipFile(buf,'w') as z:
                z.writestr('metadata.json',json.dumps(meta or {'uuid':STS,'version':15,'shell-version':['49','50']}))
                for f in ('extension.js','eventHandler.js','windowPlacement.js','workspaceManager.js','windowFilter.js','prefs.js','constants.js'):
                    if f!=missing: z.writestr(f,'// test fixture')
                z.writestr(f'schemas/{SCHEMA}.gschema.xml',f'<schemalist><schema id="{SCHEMA}" path="{PATH}"><key name="place-next-to-current" type="b"><default>false</default></key></schema></schemalist>')
                if extra: z.writestr(*extra)
            return buf.getvalue()
        def checkzip(self,**kw):
            with tempfile.TemporaryDirectory() as t: return unpack(self.fixture(**kw),Path(t))
        def test_good_archive(self): self.assertEqual(self.checkzip()['version'],15)
        def test_wrong_uuid(self):
            with self.assertRaises(ValueError): self.checkzip(meta={'uuid':'other','version':15,'shell-version':['50']})
        def test_wrong_version(self):
            with self.assertRaises(ValueError): self.checkzip(meta={'uuid':STS,'version':14,'shell-version':['50']})
        def test_wrong_shell(self):
            with self.assertRaises(ValueError): self.checkzip(meta={'uuid':STS,'version':15,'shell-version':['49']})
        def test_missing_file(self):
            with self.assertRaises(ValueError): self.checkzip(missing='windowPlacement.js')
        def test_traversal(self):
            with self.assertRaises(ValueError): self.checkzip(extra=('../escape','no'))
        def test_absolute(self):
            with self.assertRaises(ValueError): self.checkzip(extra=('/escape','no'))
        def test_symlink(self):
            i=zipfile.ZipInfo('evil');i.create_system=3;i.external_attr=(stat.S_IFLNK|0o777)<<16
            with self.assertRaises(ValueError): self.checkzip(extra=(i,'/tmp'))
        def test_parse_empty(self): self.assertEqual(parse_list('@as []'),[])
        def test_parse_names(self): self.assertEqual(parse_list("['x', 'y']"),['x','y'])
        def test_parse_bad(self):
            with self.assertRaises(ValueError): parse_list('123')
        def test_extensions(self):
            e,d=arrays(['other',*BAD],list(VISUAL),VISUAL|BAD|{STS,GUARD}); self.assertIn('other',e);self.assertIn(STS,e);self.assertIn(GUARD,e);self.assertFalse(BAD&set(e));self.assertTrue(BAD<=set(d));self.assertTrue(VISUAL<=set(e));self.assertFalse(VISUAL&set(d))
        def test_no_guard(self):
            e,d=arrays([GUARD],[],{GUARD,STS},False);self.assertNotIn(GUARD,e);self.assertIn(GUARD,d)
        def test_idempotent_arrays(self):
            ids=VISUAL|BAD|{STS,GUARD};e,d=arrays([],[],ids);self.assertEqual((e,d),arrays(e,d,ids))
        def test_complete_replacement(self):
            with tempfile.TemporaryDirectory() as t:
                a,b=Path(t)/'a',Path(t)/'b';a.mkdir();b.mkdir();(a/'new').write_text('ok');(b/'old').write_text('old');replace(a,b);self.assertEqual((b/'new').read_text(),'ok');self.assertFalse((b/'old').exists())
        def test_new_install(self):
            with tempfile.TemporaryDirectory() as t:
                a,b=Path(t)/'a',Path(t)/'b';a.mkdir();(a/'new').write_text('ok');replace(a,b);self.assertEqual((b/'new').read_text(),'ok')
        def test_schema(self):
            with tempfile.TemporaryDirectory() as t:
                p=Path(t);unpack(self.fixture(),p);self.assertEqual(configure_extension(p),['place-next-to-current'])
        def mock_session(self, fail=False):
            from unittest.mock import patch
            from contextlib import ExitStack
            with tempfile.TemporaryDirectory() as t, ExitStack() as stack:
                root=Path(t); data=root/'extensions'; state=root/'state'; data.mkdir()
                orig=data/STS; orig.mkdir();(orig/'extension.js').write_text('original source');(orig/'metadata.json').write_text('{}')
                settings={(s,k):v for s,k,v in GLOBAL};settings['org.gnome.mutter','dynamic-workspaces']='false'
                settings.update({(SHELL,'enabled-extensions'):repr([STS,*BAD]),(SHELL,'disabled-extensions'):'@as []',(SHELL,'disable-user-extensions'):'true'})
                initial=dict(settings); dconf={'content':'[/]\nkey=true'}; attempts=[]
                def fake_run(*a,check=True,input=None):
                    if a==('gnome-shell','--version'): return 'GNOME Shell 50.1'
                    if a[:2]==('gsettings','get'): return settings[a[2],a[3]]
                    if a[:2]==('gsettings','set'):
                        if fail and a[2:]==('org.gnome.desktop.interface','enable-animations','true') and not attempts:
                            attempts.append(True);raise RuntimeError('simulated write failure')
                        settings[a[2],a[3]]=a[4];return ''
                    if a[:2]==('dconf','dump'): return dconf['content']
                    if a[:2]==('dconf','reset'): dconf['content']='';return ''
                    if a[:2]==('dconf','load'): dconf['content']=input.strip();return ''
                    return ''
                mod=sys.modules[__name__]
                stack.enter_context(patch.object(mod,'DATA',data));stack.enter_context(patch.object(mod,'STATE',state));stack.enter_context(patch.object(mod,'run',fake_run));stack.enter_context(patch.object(mod,'installed_ids',lambda:VISUAL|BAD|{STS,GUARD}));stack.enter_context(patch('os.geteuid',return_value=1000));stack.enter_context(patch.dict(os.environ,{'XDG_SESSION_TYPE':'wayland'}));stack.enter_context(patch('shutil.which',return_value='/mock/tool'))
                archive=root/'fixture.zip';archive.write_bytes(self.fixture())
                if fail:
                    with self.assertRaisesRegex(RuntimeError,'simulated'): install(archive=archive)
                else:
                    install(archive=archive)
                    self.assertEqual((data/STS/'extension.js').read_text(),'// test fixture');self.assertTrue((data/GUARD/'metadata.json').exists());self.assertEqual(settings['org.gnome.mutter','dynamic-workspaces'],'true');self.assertEqual(settings[SHELL,'disable-user-extensions'],'false');self.assertIn(STS,parse_list(settings[SHELL,'enabled-extensions']))
                    restore(Path((state/'last-backup').read_text()))
                self.assertEqual(settings,initial);self.assertEqual((data/STS/'extension.js').read_text(),'original source');self.assertFalse((data/GUARD).exists());self.assertEqual(dconf['content'],'[/]\nkey=true')
        def test_mock_install_and_undo(self): self.mock_session()
        def test_mock_failed_install_rollback(self): self.mock_session(fail=True)
        def test_guard_syntax_and_behavior(self):
            if not shutil.which('node'): self.skipTest('Node.js unavailable')
            js=GUARD_JS.replace("import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';",'class Extension {}').replace("import * as Main from 'resource:///org/gnome/shell/ui/main.js';",'const Main = {overview: {}};')
            js+='''\nimport assert from 'node:assert/strict';
let calls=0; const obj={x:3};
assert.equal(makeGuard(function(x){calls++;return this.x+x;}).call(obj,4),7);assert.equal(calls,1);
for(const a of ['HIDDEN','HIDING','SHOWING','SHOWN']) for(const b of ['HIDDEN','HIDING','SHOWING','SHOWN']) assert.doesNotThrow(()=>makeGuard(()=>{throw Error(`Invalid overview shown transition from ${a} to ${b}`);})());
assert.throws(()=>makeGuard(()=>{throw Error('unrelated error');})(),/unrelated/);
const original=function(){return 42}; Main.overview._changeShownState=original; const ext=new LiMacOverviewGuard();ext.enable(); const first=Main.overview._changeShownState;ext.enable();assert.equal(first,Main.overview._changeShownState);assert.equal(first(),42);ext.disable();assert.equal(Main.overview._changeShownState,original);ext.disable();
ext.enable();const other=()=>99;Main.overview._changeShownState=other;ext.disable();assert.equal(Main.overview._changeShownState,other);'''
            with tempfile.TemporaryDirectory() as t:
                p=Path(t)/'test.mjs';p.write_text(js);run('node','--check',str(p));run('node',str(p))
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(T)
    if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful(): raise SystemExit(1)

def main():
    p=argparse.ArgumentParser(description=__doc__);m=p.add_mutually_exclusive_group();m.add_argument('--status',action='store_true');m.add_argument('--undo',action='store_true');m.add_argument('--self-test',action='store_true');p.add_argument('--no-guard',action='store_true');p.add_argument('--archive',help='Optional local official v15 ZIP');a=p.parse_args()
    if a.self_test: self_test();return
    if a.status: status();return
    if a.undo: restore(Path((STATE/'last-backup').read_text().strip()));return
    install(a.no_guard,a.archive)
if __name__=='__main__':
    try: main()
    except (Exception,KeyboardInterrupt) as e: print('LiMac recovery stopped:',e,file=sys.stderr);sys.exit(1)
