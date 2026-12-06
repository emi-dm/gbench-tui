"""Zero-dependency completion notifications with `logo-gbt.png` branding (macOS + Linux)."""
from __future__ import annotations

import shutil
import subprocess
import sys

from . import branding

_MACOS_JXA = """
ObjC.import("Foundation");
ObjC.import("AppKit");
function run(argv) {
  var title = argv[0] || "gbench-tui";
  var body = argv[1] || "";
  var iconPath = argv[2] || "";
  try {
    var center = $.NSUserNotificationCenter.defaultUserNotificationCenter;
    if (center) {
      var n = $.NSUserNotification.alloc.init;
      n.title = $(title);
      n.informativeText = $(body);
      if (iconPath) {
        var img = $.NSImage.alloc.initWithContentsOfFile($(iconPath));
        if (img) {
          n.contentImage = img;
        }
      }
      center.deliverNotification(n);
      $.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(0.15));
      return;
    }
  } catch (e) {}
  var app = Application.currentApplication();
  app.includeStandardAdditions = true;
  app.displayNotification(body, { withTitle: title });
}
""".strip()


def notify(title: str, body: str, bell: bool = True, native: bool = True) -> None:
    """Rings the terminal bell and triggers an OS desktop notification with `logo-gbt.png`. Never raises."""
    if bell:
        try:
            sys.stdout.write("\a")
            sys.stdout.flush()
        except OSError:
            pass
    if not native:
        return
    clean_t = str(title or "gbench-tui").replace("\n", " ").strip()[:80]
    clean_b = str(body or "").replace("\n", " ").strip()[:200]
    logo = branding.logo_path(small=True)
    icon_str = str(logo) if logo and logo.is_file() else ""
    try:
        if sys.platform == "darwin":
            tn = shutil.which("terminal-notifier")
            if tn:
                cmd = [tn, "-title", clean_t, "-message", clean_b, "-group", "gbench-tui"]
                if icon_str:
                    cmd += ["-contentImage", icon_str, "-appIcon", icon_str]
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            elif shutil.which("osascript"):
                subprocess.Popen(
                    ["osascript", "-l", "JavaScript", "-e", _MACOS_JXA, clean_t, clean_b, icon_str],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
        elif sys.platform.startswith("linux") and shutil.which("notify-send"):
            cmd = ["notify-send", "--app-name=gbench-tui"]
            if icon_str:
                cmd += ["-i", icon_str]
            cmd += [clean_t, clean_b]
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


send = notify
