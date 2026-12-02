#!/usr/bin/env python3
"""LiMac Home R2 — additive leftmost workspace reservation for Recovery R1.
No sudo, no network, no edits to ScreenToSpace, no changes to gestures/Alt+Tab.
Usage: python3 limac-home-r2.py [--status | --undo | --self-test]
"""
import argparse, ast, hashlib, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
UUID = 'limac-home@local'
STS = 'screentospace@dilzhan.dev'
GUARD = 'limac-overview-guard@local'
ROOT = Path(os.environ.get('XDG_DATA_HOME', Path.home()/'.local/share'))/'gnome-shell/extensions'
SHELL = 'org.gnome.shell'
META = {'uuid': UUID, 'name': 'LiMac Home R2', 'description': 'Reserve the leftmost desktop without changing native gestures or ScreenToSpace.', 'shell-version':['50'], 'version':2}

SOURCE = "// SPDX-License-Identifier: GPL-2.0-or-later\nimport GLib from 'gi://GLib';\nimport Gio from 'gi://Gio';\nimport Meta from 'gi://Meta';\nimport * as Main from 'resource:///org/gnome/shell/ui/main.js';\nimport {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';\n\n// Never activate a workspace, move a window, or intercept an input event.\nexport function reconcile(manager, pin, normalWindows, expanded, busy, now) {\n    const count = manager.get_n_workspaces();\n    const first = manager.get_workspace_by_index(0);\n    if (!first) return 'no-workspace';\n    const windows = normalWindows(first);\n    // Avoid pinning a sole empty workspace: GNOME already preserves it.\n    if (count > 1 || windows.length) pin(first);\n    if (busy) return 'busy';\n    // A desktop with ordinary windows is a valid home. ScreenToSpace handles\n    // mixed workspaces; don't interfere with its per-window placement logic.\n    if (!windows.length || !windows.every(expanded)) return 'home';\n    // A lone fullscreen application may have been skipped by ScreenToSpace.\n    // Reuse the empty trailing desktop only if it has no normal/dialog windows.\n    // Otherwise append a fresh workspace. Reorder the workspace, not its apps.\n    let spare = count > 1 ? manager.get_workspace_by_index(count - 1) : null;\n    if (!spare || normalWindows(spare).length || spare === manager.get_active_workspace()) {\n        spare = manager.append_new_workspace(false, now());\n    }\n    if (!spare || spare === first || normalWindows(spare).length) return 'no-spare';\n    pin(spare);\n    manager.reorder_workspace(spare, 0);\n    if (manager.get_workspace_by_index(0) !== spare) throw Error('Workspace reorder failed');\n    return 'inserted';\n}\n\nexport default class LiMacHome extends Extension {\n    enable() {\n        this._manager = global.workspace_manager;\n        this._settings = new Gio.Settings({schema_id: 'org.gnome.mutter'});\n        this._signals = [];\n        this._timer = 0;\n        this._pending = 0;\n        this._failed = false;\n        this._pins = new Map();\n        const m = this._manager;\n        for (const name of ['get_n_workspaces','get_workspace_by_index','append_new_workspace','reorder_workspace','get_active_workspace'])\n            if (typeof m[name] !== 'function') throw Error('LiMac Home: missing '+name);\n        if (typeof Main.wm?.keepWorkspaceAlive !== 'function') throw Error('LiMac Home: unsupported workspace keep-alive API');\n        const connect = (object, signal) => this._signals.push([object, object.connect(signal, () => this._schedule())]);\n        try {\n            connect(m, 'notify::n-workspaces');\n            connect(m, 'workspaces-reordered');\n            connect(global.window_manager, 'size-changed');\n            connect(global.window_manager, 'map');\n            connect(global.window_manager, 'destroy');\n            connect(Main.overview, 'hidden');\n            connect(this._settings, 'changed::dynamic-workspaces');\n            this._timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 2, () => {\n                this._run();\n                return this._failed ? GLib.SOURCE_REMOVE : GLib.SOURCE_CONTINUE;\n            });\n            this._schedule();\n            console.log('LiMac Home R2: enabled; native gestures unchanged');\n        } catch (e) { this.disable(); throw e; }\n    }\n    _schedule() {\n        if (this._failed) return;\n        if (this._pending) GLib.source_remove(this._pending);\n        this._pending = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 650, () => {\n            this._pending = 0;\n            this._run();\n            return GLib.SOURCE_REMOVE;\n        });\n    }\n    _windows(ws) {\n        return ws.list_windows().filter(w => !w.is_on_all_workspaces() &&\n            !w.is_override_redirect() &&\n            !w.is_always_on_all_workspaces() &&\n            [Meta.WindowType.NORMAL, Meta.WindowType.DIALOG, Meta.WindowType.MODAL_DIALOG, Meta.WindowType.UTILITY].includes(w.get_window_type()));\n    }\n    _expanded(w) {\n        // Attached dialogs inherit the state of their parent.\n        const parent = w.get_transient_for();\n        if (parent && parent !== w) w = parent;\n        if (w.minimized) return false;\n        return w.is_fullscreen() || (typeof w.is_maximized === 'function' ? w.is_maximized() :\n            typeof w.get_maximized === 'function' && w.get_maximized() === Meta.MaximizeFlags.BOTH);\n    }\n    _pin(ws) {\n        const now = GLib.get_monotonic_time();\n        if (now - (this._pins.get(ws) ?? -100000000) < 4000000) return;\n        Main.wm.keepWorkspaceAlive(ws, 12000);\n        this._pins.set(ws, now);\n    }\n    _run() {\n        if (this._failed || !this._settings.get_boolean('dynamic-workspaces') || Main.layoutManager.monitors.length !== 1 || Main.sessionMode.isLocked) return;\n        try {\n            const m = this._manager;\n            const live = new Set(Array.from({length:m.get_n_workspaces()}, (_,i) => m.get_workspace_by_index(i)));\n            for (const ws of this._pins.keys()) if (!live.has(ws)) this._pins.delete(ws);\n            // Never reorder during an overview or workspace animation. A pending\n            // size change is allowed to settle before the periodic fallback runs.\n            const busy = !!(this._pending || Main.overview.visible || Main.overview.animationInProgress || Main.wm._workspaceAnimation?._switchData);\n            const result = reconcile(m, ws=>this._pin(ws), ws=>this._windows(ws), w=>this._expanded(w), busy, ()=>global.get_current_time());\n            if (result === 'inserted') console.log('LiMac Home R2: reserved leftmost desktop');\n        } catch (e) {\n            this._failed = true;\n            console.error('LiMac Home R2 stopped safely: '+e.stack);\n            // Leave all native handlers untouched. No repeating failed operation.\n        }\n    }\n    disable() {\n        if (this._pending) GLib.source_remove(this._pending);\n        // The periodic source may already have self-removed on failure.\n        if (this._timer && GLib.MainContext.default().find_source_by_id(this._timer)) GLib.source_remove(this._timer);\n        this._pending = this._timer = 0;\n        for (const [obj,id] of this._signals ?? []) obj.disconnect(id);\n        this._signals = [];\n        this._pins?.clear();\n        this._pins = null;\n        this._manager = this._settings = null;\n        // GNOME's short keep-alive leases expire on their own.\n    }\n}\n"

def run(*args, check=True):
    p = subprocess.run(args, text=True, capture_output=True, timeout=15)
    if check and p.returncode:
        raise RuntimeError(f'{args[0]}: {p.stderr.strip() or p.stdout.strip()}')
    return p.stdout.strip()

def get(schema, key): return run('gsettings','get',schema,key)
def parse(value):
    result = ast.literal_eval(value.removeprefix('@as '))
    if not isinstance(result,list) or not all(isinstance(v,str) for v in result):
        raise ValueError('Expected a GSettings string array')
    return result

def member_lists(enabled, disabled, enable):
    # Preserve all other entries including their ordering.
    e = [x for x in enabled if x != UUID]
    d = [x for x in disabled if x != UUID]
    if enable: e.append(UUID)
    else: d.append(UUID)
    return e,d

def setlist(key, values):
    run('gsettings','set',SHELL,key,repr(values))
    if parse(get(SHELL,key)) != values: raise RuntimeError(f'{key} did not stick')

def configuration():
    return (parse(get(SHELL,'enabled-extensions')),parse(get(SHELL,'disabled-extensions')))

def hash_tree(path):
    h=hashlib.sha256()
    for p in sorted(path.rglob('*')):
        if p.is_file():
            h.update(str(p.relative_to(path)).encode()+b'\0')
            h.update(p.read_bytes())
    return h.hexdigest()

def write_addon(root):
    dest=root/UUID
    expected={'metadata.json':json.dumps(META,indent=2)+'\n','extension.js':SOURCE}
    if dest.exists():
        if dest.is_symlink() or not dest.is_dir() or any(not (dest/name).is_file() or (dest/name).read_text()!=content for name,content in expected.items()):
            raise RuntimeError(f'Different add-on already exists at {dest}; refusing to overwrite it')
        return False
    root.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.limac-home-stage-',dir=root) as t:
        stage=Path(t)/'addon';stage.mkdir()
        for name,content in expected.items(): (stage/name).write_text(content)
        stage.rename(dest)
    return True

def preflight():
    if os.geteuid()==0: raise RuntimeError('Run as your normal GNOME user, without sudo')
    if os.environ.get('XDG_SESSION_TYPE')!='wayland': raise RuntimeError('Run inside the working GNOME Wayland session')
    if not re.search(r'\b50(?:\.|\b)',run('gnome-shell','--version')): raise RuntimeError('This add-on is for GNOME 50')
    if get(SHELL,'disable-user-extensions')!='false': raise RuntimeError('User extensions are disabled; restore working R1 before adding Home R2')
    if get('org.gnome.mutter','dynamic-workspaces')!='true': raise RuntimeError('Dynamic workspaces are not enabled; restore working R1 before adding Home R2')
    enabled,disabled=configuration()
    for uuid in (STS,GUARD):
        if uuid not in enabled or uuid in disabled: raise RuntimeError(f'Working R1 component is not enabled: {uuid}')
        if not (ROOT/uuid/'metadata.json').is_file(): raise RuntimeError(f'Working R1 component missing: {uuid}')
    if str(json.loads((ROOT/STS/'metadata.json').read_text()).get('version'))!='15': raise RuntimeError('Expected the working ScreenToSpace v15 from Recovery R1')
    for s in ('org.gnome.shell.app-switcher','org.gnome.shell.window-switcher'):
        if get(s,'current-workspace-only')!='false': raise RuntimeError('Global Alt+Tab setting is not present; refusing to alter your working configuration')
    return enabled,disabled

def install():
    e,d=preflight()
    hashes={u:hash_tree(ROOT/u) for u in (STS,GUARD)}
    created=write_addon(ROOT)
    try:
        ne,nd=member_lists(e,d,True)
        if nd!=d: setlist('disabled-extensions',nd)
        if ne!=e: setlist('enabled-extensions',ne)
        if any(hash_tree(ROOT/u)!=h for u,h in hashes.items()): raise RuntimeError('R1 files unexpectedly changed; check concurrent extension updates')
    except BaseException:
        # Undo only our UUID; do not overwrite unrelated live changes.
        try:
            ce,cd=configuration()
            ce=[x for x in ce if x!=UUID]+([UUID] if UUID in e else [])
            cd=[x for x in cd if x!=UUID]+([UUID] if UUID in d else [])
            setlist('enabled-extensions',ce);setlist('disabled-extensions',cd)
        finally:
            if created and UUID not in e: shutil.rmtree(ROOT/UUID,ignore_errors=True)
        raise
    print('Home R2 staged. ScreenToSpace and R1 guard files unchanged (SHA-256 verified).')
    print('Save your work, log out and log in once. No other changes required.')

def undo():
    # Leave files in place, so no running Shell module is deleted underneath it.
    run('gnome-extensions','disable',UUID,check=False)
    e,d=configuration();ne,nd=member_lists(e,d,False)
    if ne!=e: setlist('enabled-extensions',ne)
    if nd!=d: setlist('disabled-extensions',nd)
    print('Only Home R2 disabled. R1 and global Alt+Tab are untouched.')
    print('Short workspace keep-alive leases expire within 12 seconds; log out/in if needed.')

def status():
    print(run('gnome-shell','--version'));print('Session:',os.environ.get('XDG_SESSION_TYPE'))
    for schema,key in [('org.gnome.mutter','dynamic-workspaces'),('org.gnome.shell.app-switcher','current-workspace-only'),('org.gnome.shell.window-switcher','current-workspace-only')]: print(schema,key,get(schema,key))
    for uuid in (STS,GUARD,UUID): print(run('gnome-extensions','info',uuid,check=False))
    if shutil.which('journalctl'):
        output=run('journalctl','--user','-b','--since','10 minutes ago','--no-pager',check=False)
        print('\n'.join(x for x in output.splitlines() if 'LiMac Home' in x)[-4000:])

def self_test():
    import unittest
    class Tests(unittest.TestCase):
        def test_add_only_own_id(self):
            e,d=member_lists([STS,GUARD,'theme'],['other'],True);self.assertEqual(e,[STS,GUARD,'theme',UUID]);self.assertEqual(d,['other'])
        def test_remove_disabled(self): self.assertEqual(member_lists([STS],['other',UUID],True),([STS,UUID],['other']))
        def test_disable_only_own(self): self.assertEqual(member_lists([UUID,STS,GUARD],['other'],False),([STS,GUARD],['other',UUID]))
        def test_idempotent(self):
            e,d=member_lists([STS,GUARD],[],True);self.assertEqual(member_lists(e,d,True),(e,d))
        def test_parse_empty(self): self.assertEqual(parse('@as []'),[])
        def test_parse_bad(self):
            with self.assertRaises(ValueError):parse('123')
        def test_stage(self):
            with tempfile.TemporaryDirectory() as t:
                root=Path(t);self.assertTrue(write_addon(root));self.assertEqual((root/UUID/'extension.js').read_text(),SOURCE);self.assertFalse(write_addon(root))
        def test_existing_r1_untouched(self):
            with tempfile.TemporaryDirectory() as t:
                root=Path(t);(root/STS).mkdir();(root/STS/'extension.js').write_text('original');h=hash_tree(root/STS);write_addon(root);self.assertEqual(hash_tree(root/STS),h)
        def test_existing_different_addon(self):
            with tempfile.TemporaryDirectory() as t:
                root=Path(t);(root/UUID).mkdir();(root/UUID/'extension.js').write_text('other')
                with self.assertRaises(RuntimeError):write_addon(root)
                self.assertEqual((root/UUID/'extension.js').read_text(),'other')
        def test_metadata(self):self.assertEqual(META['uuid'],UUID);self.assertEqual(META['shell-version'],['50'])
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    return 0 if result.wasSuccessful() else 1

def main():
    p=argparse.ArgumentParser(description=__doc__);g=p.add_mutually_exclusive_group();g.add_argument('--undo',action='store_true');g.add_argument('--status',action='store_true');g.add_argument('--self-test',action='store_true');a=p.parse_args()
    try:
        if a.self_test:return self_test()
        if a.undo:undo()
        elif a.status:status()
        else:install()
        return 0
    except (Exception,KeyboardInterrupt) as e:
        print('LiMac Home R2:',e,file=sys.stderr);return 1
if __name__=='__main__':sys.exit(main())
