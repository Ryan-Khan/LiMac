#!/usr/bin/env python3
"""LiMac R5: startup-only background placement; no sudo or settings changes.
Run as the GNOME desktop user. --self-test (Node required), --status, --undo.
"""
import argparse, ast, hashlib, json, os, re, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT=Path(os.environ.get('XDG_DATA_HOME',str(Path.home()/'.local/share')))/'gnome-shell/extensions'
STATE=Path.home()/'.local/state/limac-startup-r5'
STS='screentospace@dilzhan.dev'; HOME='limac-home@local'; GUARD='limac-overview-guard@local'
MARK='LiMac R5 background startup'
R4='LiMac R4 startup quiet period'
OLD_BUSY='const busy = !!(this._pending || Main.overview.visible || Main.overview.animationInProgress || Main.wm._workspaceAnimation?._switchData);'
R4_BUSY='const busy = !!(GLib.get_monotonic_time() < liMacHomeStartupUntil || Main.layoutManager._startingUp || this._pending || Main.overview.visible || Main.overview.animationInProgress || Main.wm._workspaceAnimation?._switchData);'
POLICY=r'''// LiMac R5 background startup. No input handlers or timers.
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
const LIMIT = 45_000_000;
const TICKS = __CLK_TCK__;
let state = null;
let recovered = false;
function shellAge() {
    const read = path => new TextDecoder().decode(GLib.file_get_contents(path)[1]);
    const stat = read('/proc/self/stat');
    const start = Number(stat.slice(stat.lastIndexOf(')') + 1).trim().split(/\s+/)[19]);
    const uptime = Number(read('/proc/uptime').split(/\s+/)[0]);
    return (uptime - start / TICKS) * 1e6;
}
function lastInput() {
    const idle = global.backend.get_core_idle_monitor().get_idletime();
    if (!Number.isFinite(idle) || idle < 0) throw Error('idle unavailable');
    return GLib.get_monotonic_time() - idle * 1000;
}
export function initialize() {
    if (state !== null) return;
    state = {ended: true};
    try {
        const age = shellAge();
        if (!Number.isFinite(age) || age < 0 || age >= LIMIT) return;
        state = {ended: false, deadline: GLib.get_monotonic_time() + LIMIT - age, input: lastInput()};
        console.log('LiMac R5: startup policy armed');
    } catch (e) { console.log('LiMac R5: startup policy unavailable; native behaviour retained'); }
}
export function startupActive() {
    initialize();
    if (state.ended) return false;
    try {
        // Any fresh hardware input, including input delivered to an app, ends
        // the policy permanently. No capture, no key bindings, no forced swipes.
        if (GLib.get_monotonic_time() >= state.deadline || lastInput() > state.input + 100_000 || Main.sessionMode.isLocked) {
            state.ended = true;
            console.log('LiMac R5: native workspace behaviour resumed (input, lock or startup deadline)');
            return false;
        }
        return Main.layoutManager.monitors.length === 1 &&
            new Gio.Settings({schema_id:'org.gnome.mutter'}).get_boolean('dynamic-workspaces');
    } catch (e) { state.ended = true; return false; }
}
function occupied(ws) {
    return ws.list_windows().some(w => !w.is_always_on_all_workspaces() && !w.is_on_all_workspaces() && !w.is_override_redirect());
}
export function spareWorkspace(manager, source, now) {
    const home = manager.get_workspace_by_index(0);
    const active = manager.get_active_workspace();
    let target = null;
    for (let i = 1; i < manager.get_n_workspaces(); i++) {
        const candidate = manager.get_workspace_by_index(i);
        if (candidate && candidate !== source && candidate !== active && !occupied(candidate)) {
            target = candidate; break;
        }
    }
    if (!target) target = manager.append_new_workspace(false, now());
    if (!target || target === home || target === source || target === active || occupied(target)) return null;
    // Prevent Mutter's dynamic-workspace cleanup from deleting either space.
    Main.wm.keepWorkspaceAlive(home, 12000);
    Main.wm.keepWorkspaceAlive(target, 12000);
    return target;
}
export function backgroundPlace(handler, window) {
    if (!startupActive()) return false;
    const manager = global.workspace_manager;
    const source = window.get_workspace();
    if (!source) return false;
    const home = manager.get_workspace_by_index(0);
    // Leave a lone window already off Home where it is; no extra workspace.
    const others = handler._getOtherWindowsOnMonitor(source, window, window.get_monitor());
    if (source !== home && others.length === 0) return true;
    const target = spareWorkspace(manager, source, () => global.get_current_time());
    if (!target) return false;
    const oldIndex = source.index();
    window.change_workspace(target);
    if (window.get_workspace() !== target) return false;
    handler.markWindowAsPlaced(window, oldIndex);
    console.log('LiMac R5: startup window placed in background ' + oldIndex + ' -> ' + target.index() + ' [' + (window.get_wm_class?.() ?? 'unknown app') + ']');
    return true;
}
export function backgroundHome(manager, first, windows, pin, now) {
    if (!startupActive() || manager.get_active_workspace() !== first) return false;
    const target = spareWorkspace(manager, first, now);
    if (!target) return false;
    pin(first); pin(target);
    // Parent windows first, because Mutter may move attached dialogs with them.
    const sorted = [...windows].sort((a,b) => Number(!!a.get_transient_for()) - Number(!!b.get_transient_for()));
    for (const w of sorted) {
        if (w.get_workspace() === first) w.change_workspace(target);
    }
    if (windows.some(w => w.get_workspace() === first)) return false;
    console.log('LiMac R5: kept active Home in place');
    return true;
}
export function recoverHomeOnce(manager, normalWindows, expanded, busy) {
    if (recovered || busy || Main.layoutManager._startingUp || !startupActive()) return false;
    const first = manager.get_workspace_by_index(0);
    const active = manager.get_active_workspace();
    if (!first || !active || first === active) return false;
    const windows = normalWindows(active);
    if (!windows.length || !windows.every(expanded)) return false;
    if (normalWindows(first).some(expanded)) return false;
    // Only one corrective action per new Shell process, never an enforcement loop.
    recovered = true;
    first.activate(global.get_current_time());
    console.log('LiMac R5: one-time startup Home recovery');
    return true;
}
'''

def digest(s): return hashlib.sha256(s.encode()).hexdigest()
def run(*args,check=True):
    p=subprocess.run(args,text=True,capture_output=True,timeout=25)
    if check and p.returncode: raise RuntimeError(f'{args[0]}: {p.stderr or p.stdout}')
    return p.stdout.strip()
def replace_one(s,a,b):
    if s.count(a)!=1: raise ValueError('Unrecognized source anchor: '+a[:100])
    return s.replace(a,b,1)
def clean_sts(s):
    if R4 not in s: return s
    prefix="import LiMacStartupGLib from 'gi://GLib';\nimport * as LiMacStartupMain from 'resource:///org/gnome/shell/ui/main.js';\nconst liMacStartupUntil = LiMacStartupGLib.get_monotonic_time() + 12000000;\n"
    guard='\n        // '+R4+'\n        if (LiMacStartupGLib.get_monotonic_time() < liMacStartupUntil || LiMacStartupMain.layoutManager._startingUp) {\n            return;\n        }\n'
    return replace_one(replace_one(s,prefix,''),guard,'')
def clean_home(s):
    if R4 not in s: return s
    s=replace_one(s,'const liMacHomeStartupUntil = GLib.get_monotonic_time() + 12000000;\n\n','')
    s=replace_one(s,'// '+R4+'; pin home immediately but defer workspace reordering.\n            '+R4_BUSY,OLD_BUSY)
    return s

def patch_sts(s):
    s=clean_sts(s)
    if MARK in s: raise ValueError('R5 already present; use --status or --undo')
    for a in ('markWindowAsPlaced(window, homeWorkspaceIndex)', '_getOtherWindowsOnMonitor(workspace, excludeWindow, monitor)', 'placeWindowOnWorkspace(window)', '_moveWindowToWorkspace(window, targetIndex, manager)'):
        if a not in s: raise ValueError('Unknown ScreenToSpace placement implementation: '+a)
    s=replace_one(s,'constructor(workspaceManager, settings) {','constructor(workspaceManager, settings) {\n        LiMacStartup.initialize();')
    s=replace_one(s,'_placeWindowOnWorkspaceInternal(window) {','_placeWindowOnWorkspaceInternal(window) {\n        // '+MARK+'\n        if (LiMacStartup.backgroundPlace(this, window)) return;')
    return "import * as LiMacStartup from '../limac-home@local/limacStartupR5.js';\n"+s

def patch_home(s):
    s=clean_home(s)
    if MARK in s: raise ValueError('R5 already present')
    s=replace_one(s,'enable() {\n        this._manager','enable() {\n        LiMacStartup.initialize();\n        this._manager')
    s=replace_one(s,'expanded, busy, now) {','expanded, busy, now, background = null) {')
    s=replace_one(s,"if (!windows.length || !windows.every(expanded)) return 'home';","if (!windows.length || !windows.every(expanded)) return 'home';\n    // "+MARK+"\n    if (background?.(first, windows)) return 'background';")
    s=replace_one(s,'busy, ()=>global.get_current_time());','busy, ()=>global.get_current_time(),\n                (first, windows) => LiMacStartup.backgroundHome(m, first, windows, ws=>this._pin(ws), ()=>global.get_current_time()));\n            LiMacStartup.recoverHomeOnce(m, ws=>this._windows(ws), w=>this._expanded(w), busy || result === \'inserted\' || result === \'background\');')
    return "import * as LiMacStartup from './limacStartupR5.js';\n"+s

def policy(): return POLICY.replace('__CLK_TCK__',str(os.sysconf('SC_CLK_TCK')))
def syntax(s):
    node=shutil.which('node')
    if not node: return False
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/'check.mjs';p.write_text(s);run(node,'--check',str(p))
    return True

def atomic(p,s):
    p.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',dir=p.parent,delete=False) as f: f.write(s);tmp=Path(f.name)
    try:
        if p.exists(): shutil.copymode(p,tmp)
        else: tmp.chmod(0o644)
        os.replace(tmp,p)
    finally: tmp.unlink(missing_ok=True)

def paths(): return [ROOT/STS/'windowPlacement.js',ROOT/HOME/'extension.js',ROOT/HOME/'limacStartupR5.js']
def config():
    return ast.literal_eval(run('gsettings','get','org.gnome.shell','enabled-extensions').removeprefix('@as '))
def preflight():
    if os.geteuid()==0 or os.environ.get('XDG_SESSION_TYPE')!='wayland': raise RuntimeError('Run without sudo inside GNOME Wayland.')
    if not re.search(r'\b50(?:\.|\b)',run('gnome-shell','--version')): raise RuntimeError('GNOME 50 required.')
    if not all(u in config() for u in (STS,HOME,GUARD)): raise RuntimeError('R1 and R2 must already be enabled; no settings changed.')
    for schema,key,expected in [('org.gnome.shell','disable-user-extensions','false'),('org.gnome.mutter','dynamic-workspaces','true'),('org.gnome.shell.app-switcher','current-workspace-only','false'),('org.gnome.shell.window-switcher','current-workspace-only','false')]:
        if run('gsettings','get',schema,key)!=expected: raise RuntimeError(f'Unexpected setting {schema} {key}; no settings changed.')
    if str(json.loads((ROOT/STS/'metadata.json').read_text()).get('version'))!='15': raise RuntimeError('Expected ScreenToSpace v15; refusing unknown version.')

def install():
    preflight()
    manifest=STATE/'manifest.json'
    if manifest.exists(): raise RuntimeError('R5 backup exists. Use --status or --undo.')
    a,b,c=paths()
    if any(p.is_symlink() for p in (a,b,c)) or c.exists(): raise RuntimeError('Unexpected helper or symlink; no changes.')
    before=[a.read_text(),b.read_text(),None]
    after=[patch_sts(before[0]),patch_home(before[1]),policy()]
    checked=[syntax(s) for s in after]
    if not all(checked): print('Node not installed; local JavaScript syntax check unavailable. Author-side tests supplied.')
    STATE.mkdir(parents=True,exist_ok=True)
    records=[]
    for i,(p,old,new) in enumerate(zip(paths(),before,after)):
        bak=STATE/f'{i}.original'
        if old is not None: atomic(bak,old)
        records.append({'path':str(p),'backup':str(bak) if old is not None else None,'after':digest(new)})
    atomic(manifest,json.dumps(records,indent=2))
    try:
        for p,new in zip(paths(),after): atomic(p,new)
        assert all(digest(p.read_text())==r['after'] for p,r in zip(paths(),records))
    except BaseException:
        for p,old in zip(paths(),before):
            if old is None: p.unlink(missing_ok=True)
            else: atomic(p,old)
        manifest.unlink(missing_ok=True)
        raise
    print('LiMac R5 staged. Only two workspace source files and one helper changed.')
    print('No extensions disabled, no settings changed, no forced logout. Save work and log out/in.')

def undo():
    manifest=STATE/'manifest.json'
    records=json.loads(manifest.read_text())
    if [r['path'] for r in records]!=[str(p) for p in paths()]: raise RuntimeError('Backup paths differ; refusing.')
    for p,r in zip(paths(),records):
        if not p.exists() or digest(p.read_text())!=r['after']: raise RuntimeError(f'{p} changed after installation; refusing automatic overwrite.')
    for p,r in zip(paths(),records):
        if r['backup']: atomic(p,Path(r['backup']).read_text())
        else: p.unlink()
    manifest.unlink()
    print('R5 undone; previous files restored. Log out/in.')

def status():
    for p in paths(): print(p, 'present' if p.exists() else 'missing', 'R5' if p.exists() and MARK in p.read_text() else '')
    for u in (STS,HOME,GUARD): print(run('gnome-extensions','info',u,check=False))
    print('Recent workspace logs:')
    out=run('journalctl','--user','-b','--no-pager','-n','3000',check=False)
    print('\n'.join(x for x in out.splitlines() if re.search(r'LiMac R5|LiMac Home|record is undefined|screentospace|JS ERROR',x,re.I))[-12000:])

# Standalone mocked GNOME test harness, executed by --self-test.
TEST_JS=r'''
const assert=(v,m)=>{if(!v)throw Error(m);};
let clock=5e6, idle=5000, age=5e6, locked=false, monitors=[{}], dynamic=true, pins=[], activates=0;
const global={backend:{get_core_idle_monitor:()=>({get_idletime:()=>idle})},get_current_time:()=>1,workspace_manager:null};
const GLib={get_monotonic_time:()=>clock,file_get_contents:p=>[true,new TextEncoder().encode(p.endsWith('uptime')?`${1000+age/1e6} 0`:'1 (gnome-shell) '+Array(19).fill('0').join(' ')+' '+(1000*TICKS)+' 0')]};
const Main={sessionMode:{get isLocked(){return locked}},layoutManager:{get monitors(){return monitors}},wm:{keepWorkspaceAlive:(w,t)=>pins.push([w,t])}};
const Gio={Settings:class{get_boolean(){return dynamic}}};
'''
TEST_CASES=r'''
function reset(){state=null;recovered=false;clock=5e6;idle=5000;age=5e6;locked=false;monitors=[{}];dynamic=true;pins=[];activates=0;}
function make(n=2){const m={ws:[],active:null,get_n_workspaces(){return this.ws.length},get_workspace_by_index(i){return this.ws[i]},get_active_workspace(){return this.active},append_new_workspace(f,t){assert(!f,'append must not activate');return add()}};function add(){const w={windows:[],list_windows(){return this.windows},index(){return m.ws.indexOf(this)},activate(){activates++;m.active=this}};m.ws.push(w);return w;}for(let i=0;i<n;i++)add();m.active=m.ws[0];global.workspace_manager=m;return m;}
function win(ws,expanded=true,parent=null){const w={ws,expanded,get_workspace(){return this.ws},get_monitor(){return 0},is_always_on_all_workspaces(){return false},is_on_all_workspaces(){return false},is_override_redirect(){return false},get_transient_for(){return parent},change_workspace(target){this.ws.windows=this.ws.windows.filter(w=>w!==this);this.ws=target;target.windows.push(this);}};ws.windows.push(w);return w;}
function handler(){return {marks:[],_getOtherWindowsOnMonitor(s,w){return s.windows.filter(x=>x!==w)},markWindowAsPlaced(w,i){this.marks.push([w,i])}};}
let count=0;function test(name,f){reset();const log=console.log;try{console.log=()=>{};f();}finally{console.log=log;}count++;console.log('PASS '+name);}
test('first startup app moves without activation',()=>{let m=make(),h=handler(),w=win(m.ws[0]);assert(backgroundPlace(h,w),'handled');assert(w.ws===m.ws[1]&&m.active===m.ws[0]&&activates===0,'home unchanged');assert(h.marks[0][1]===0,'restore origin');assert(pins.length===2,'pinned');});
test('second startup app gets separate space',()=>{let m=make(),h=handler();let a=win(m.ws[0]);backgroundPlace(h,a);let b=win(m.ws[0]);backgroundPlace(h,b);assert(a.ws!==b.ws&&m.ws.length===3&&m.active===m.ws[0],'isolated');});
test('existing normal desktop windows preserved',()=>{let m=make(),h=handler(),normal=win(m.ws[0],false),w=win(m.ws[0]);backgroundPlace(h,w);assert(normal.ws===m.ws[0]&&w.ws!==normal.ws,'normal untouched');});
test('lone background app stays on its workspace',()=>{let m=make(),h=handler(),w=win(m.ws[1]);assert(backgroundPlace(h,w)&&w.ws===m.ws[1]&&!h.marks.length,'no new space');});
test('occupied target skipped',()=>{let m=make(3),h=handler(),a=win(m.ws[1]),w=win(m.ws[0]);backgroundPlace(h,w);assert(w.ws===m.ws[2]&&a.ws===m.ws[1],'occupied skipped');});
test('active non-home empty workspace not reused',()=>{let m=make(3);m.active=m.ws[1];let w=win(m.ws[0]),h=handler();backgroundPlace(h,w);assert(w.ws===m.ws[2]&&m.active===m.ws[1],'active not reused');});
test('only workspace app creates a spare',()=>{let m=make(1),h=handler(),w=win(m.ws[0]);backgroundPlace(h,w);assert(m.ws.length===2&&m.active===m.ws[0]&&w.ws===m.ws[1],'created');});
test('R2 startup group moves without reorder',()=>{let m=make(),a=win(m.ws[0]),b=win(m.ws[0],true,a);assert(backgroundHome(m,m.ws[0],[b,a],()=>{},()=>1),'handled');assert(a.ws===b.ws&&a.ws===m.ws[1]&&m.active===m.ws[0]&&activates===0,'group');});
test('R2 normal active workspace unaffected after input',()=>{let m=make(),w=win(m.ws[0]);initialize();clock+=500000;idle=0;assert(!backgroundHome(m,m.ws[0],[w],()=>{},()=>1)&&w.ws===m.ws[0],'native');});
test('input ends startup permanently',()=>{initialize();clock+=500000;idle=0;assert(!startupActive(),'end');clock+=1000000;idle=1000;assert(!startupActive(),'no rearm');});
test('no new input remains active',()=>{initialize();clock+=1000000;idle+=1000;assert(startupActive(),'still active');});
test('deadline ends startup even without input',()=>{initialize();clock+=45000000;idle+=45000;assert(!startupActive(),'expired');});
test('late manual enable never arms',()=>{age=60000000;assert(!startupActive(),'late');});
test('locked session ends startup',()=>{initialize();locked=true;assert(!startupActive(),'locked');locked=false;assert(!startupActive(),'no unlock rearm');});
test('multi-monitor bypass',()=>{monitors=[{},{}];assert(!startupActive(),'multi');});
test('static workspace bypass',()=>{dynamic=false;assert(!startupActive(),'static');});
test('one-time recovery from preexisting app focus',()=>{let m=make(3),w=win(m.ws[2]);m.active=m.ws[2];assert(recoverHomeOnce(m,s=>s.windows,w=>w.expanded,false)&&m.active===m.ws[0],'returned');m.active=m.ws[2];assert(!recoverHomeOnce(m,s=>s.windows,w=>w.expanded,false)&&activates===1,'no loop');});
test('recovery never fights active animation',()=>{let m=make();win(m.ws[1]);m.active=m.ws[1];assert(!recoverHomeOnce(m,s=>s.windows,w=>w.expanded,true)&&activates===0,'busy');});
test('recovery never overrides intentional input',()=>{let m=make();win(m.ws[1]);m.active=m.ws[1];initialize();clock+=500000;idle=0;assert(!recoverHomeOnce(m,s=>s.windows,w=>w.expanded,false)&&activates===0,'input');});
test('recovery does not steal ordinary app focus',()=>{let m=make();win(m.ws[1],false);m.active=m.ws[1];assert(!recoverHomeOnce(m,s=>s.windows,w=>w.expanded,false)&&activates===0,'normal');});
test('randomized 100 startup sequences preserve Home',()=>{for(let i=0;i<100;i++){reset();let m=make(1+i%4),h=handler();let normal=win(m.ws[0],false);for(let j=0;j<1+i%7;j++){let w=win(m.ws[0]);assert(backgroundPlace(h,w),'move');assert(m.active===m.ws[0]&&normal.ws===m.ws[0]&&activates===0,'home');}assert(new Set(h.marks.map(([w])=>w.ws)).size===h.marks.length,'isolation');}});
console.log(count+' JavaScript scenarios passed.');
'''

def self_test():
    class Tests(unittest.TestCase):
        def test_guard_cleanup(self):
            s="import LiMacStartupGLib from 'gi://GLib';\nimport * as LiMacStartupMain from 'resource:///org/gnome/shell/ui/main.js';\nconst liMacStartupUntil = LiMacStartupGLib.get_monotonic_time() + 12000000;\nX\n        // "+R4+"\n        if (LiMacStartupGLib.get_monotonic_time() < liMacStartupUntil || LiMacStartupMain.layoutManager._startingUp) {\n            return;\n        }\nY"
            self.assertEqual(clean_sts(s),'XY')
        def test_home_cleanup(self):
            s='const liMacHomeStartupUntil = GLib.get_monotonic_time() + 12000000;\n\n// '+R4+'; pin home immediately but defer workspace reordering.\n            '+R4_BUSY
            self.assertEqual(clean_home(s),OLD_BUSY)
        def test_unknown(self):
            with self.assertRaises(ValueError): patch_sts('unknown')
        def test_unknown_home(self):
            with self.assertRaises(ValueError): patch_home('unknown')
        def test_duplicate(self):
            with self.assertRaises(ValueError): replace_one('aaa','a','b')
        def test_atomic(self):
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/'x';atomic(p,'hello');atomic(p,'world');self.assertEqual(p.read_text(),'world')
        def test_helper_syntax(self): self.assertTrue(syntax(policy()))
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    if not result.wasSuccessful(): return 1
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/'mock.mjs';s='\n'.join(x for x in policy().splitlines() if not x.startswith('import ')).replace('export function','function')
        p.write_text(TEST_JS+s+TEST_CASES)
        proc=subprocess.run(['node',str(p)]);return proc.returncode

def main():
    p=argparse.ArgumentParser(description=__doc__);g=p.add_mutually_exclusive_group();g.add_argument('--self-test',action='store_true');g.add_argument('--status',action='store_true');g.add_argument('--undo',action='store_true');a=p.parse_args()
    try:
        if a.self_test:return self_test()
        if a.status:status()
        elif a.undo:undo()
        else:install()
        return 0
    except Exception as e: print('LiMac R5:',e,file=sys.stderr);return 1
if __name__=='__main__':sys.exit(main())
