import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const XML = `<node><interface name="local.lockin.Activity"><method name="GetActive"><arg type="s" name="app_id" direction="out"/></method><method name="GetVersion"><arg type="s" name="version" direction="out"/></method></interface></node>`;
export default class LockinActivity extends Extension {
    enable() {
        this.dbus = Gio.DBusExportedObject.wrapJSObject(XML, this);
        this.dbus.export(Gio.DBus.session, '/local/lockin/Activity');
        this.owner = Gio.bus_own_name_on_connection(Gio.DBus.session, 'local.lockin.Activity', Gio.BusNameOwnerFlags.NONE, null, null);
        this.focusSignal=global.display.connect('notify::focus-window',()=>this.enforce());
        this.enforce();
    }
    GetVersion() { return '2'; }
    GetActive() {
        const window = global.display.get_focus_window();
        const app = window ? Shell.WindowTracker.get_default().get_window_app(window) : null;
        return app?.get_id() ?? '';
    }
    enforce() {
        try {
            const path=GLib.build_filenamev([GLib.get_user_data_dir(),'lockin-focus','helper-policy.json']);
            const [ok,data]=GLib.file_get_contents(path);
            if(!ok)return;
            const policy=JSON.parse(new TextDecoder().decode(data));
            if(!Number.isFinite(policy.studyEnd) || Date.now()>=policy.studyEnd || !Array.isArray(policy.blockedApps))return;
            const window=global.display.get_focus_window();
            const app=window ? Shell.WindowTracker.get_default().get_window_app(window) : null;
            const id=app?.get_id() ?? '';
            if(window && policy.blockedApps.some(candidate=>typeof candidate==='string' && candidate.toLowerCase()===id.toLowerCase()))window.minimize();
        } catch (_) {
            // Missing/invalid local policy means no app intervention; no titles are read.
        }
    }
    disable() {
        if(this.focusSignal)global.display.disconnect(this.focusSignal);
        if (this.owner) Gio.bus_unown_name(this.owner);
        if (this.dbus) this.dbus.unexport();
        this.owner = null; this.dbus = null; this.focusSignal=null;
    }
}
