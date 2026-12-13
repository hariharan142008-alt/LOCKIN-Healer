const vm=require('vm'),fs=require('fs'),assert=require('assert');
let now=1000, calls=0, current='firefox_firefox.desktop', policy={studyEnd:5000,blockedApps:['firefox_firefox.desktop']};
class Clock extends Date{static now(){return now}}
const window={minimize(){calls++}};
const globalMock={display:{get_focus_window(){return window}}};
const Shell={WindowTracker:{get_default(){return {get_window_app(){return {get_id(){return current}}}}}}};
const GLib={build_filenamev:a=>a.join('/'),get_user_data_dir:()=>'/tmp',file_get_contents:()=>[true,new TextEncoder().encode(JSON.stringify(policy))]};
const Gio={};class Extension{}
const src=fs.readFileSync('desktop/gnome-extension/extension.js','utf8').replace(/^import .*;\n/gm,'').replace('export default class LockinActivity','class LockinActivity')+'\nthis.TestHelper=LockinActivity;';
const ctx=vm.createContext({Gio,GLib,Shell,Extension,global:globalMock,Date:Clock,TextDecoder,console});vm.runInContext(src,ctx);
const helper=new ctx.TestHelper();helper.enforce();assert.equal(calls,1,'blocked Firefox minimized while study active');
current='org.gnome.Papers.desktop';helper.enforce();assert.equal(calls,1,'study app untouched');
current='firefox_firefox.desktop';now=5001;helper.enforce();assert.equal(calls,1,'Firefox untouched after expiry');
policy={studyEnd:9999,blockedApps:[]};helper.enforce();assert.equal(calls,1,'explicit allow respected');
console.log('PASS: helper policy minimizes matching apps only during Study (mocked GNOME)');
