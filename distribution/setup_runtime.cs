// Private interpreter from the official Python install-manager feed. No PATH,
// registry entries, packages or interpreter payload are added to the launcher.
using System;
using System.IO;
using System.Diagnostics;
using System.IO.Compression;
using System.Net;
using System.Security.Cryptography;
using System.Runtime.InteropServices;
using Microsoft.Win32;

internal static class SkyUseRuntime
{
    internal const string Version = "3.13.17";
    // https://www.python.org/ftp/python/index-windows.json (PythonCore, regular build)
    internal static string Hash(string platform)
    {
        switch (platform) {
            case "arm64": return "43b2c7f1c74bdbe4523e93ff9107d5a4506fb89c9440407323ba39e437ae459f";
            case "amd64": return "b26ca4b4ee51e157836049934d2b8eabd55939be296f3130254251b6df96ec2f";
            case "win32": return "e1c2384cb7103639f74a04ded039399351ae1a94287511cb9e7dd7ddc9b86b93";
            default: throw new PlatformNotSupportedException();
        }
    }

    [DllImport("kernel32.dll")]
    static extern void GetNativeSystemInfo([Out] byte[] info);
    [DllImport("kernel32.dll")]
    static extern bool IsWow64Process2(IntPtr process, out ushort guest, out ushort host);
    internal static string Platform() {
        // An x64 .NET process emulated on ARM can see AMD64 through GetNativeSystemInfo.
        ushort guest, host;
        try {
            if (IsWow64Process2(new IntPtr(-1),out guest,out host)) {
                if (host==0xAA64) return "arm64";
                if (host==0x8664) return "amd64";
                if (host==0x014C) return "win32";
            }
        } catch (EntryPointNotFoundException) {}
        var info = new byte[64];
        GetNativeSystemInfo(info);
        switch (BitConverter.ToUInt16(info, 0)) {
            case 12: return "arm64";
            case 9: return "amd64";
            case 0: return "win32";
            default: throw new PlatformNotSupportedException();
        }
    }
    internal static string Home {
        get {
            // bootstrap.py uses LOCALAPPDATA, including while a new profile is
            // being initialized. Never probe or unpack relative to the launcher.
            string local = Environment.GetEnvironmentVariable("LOCALAPPDATA");
            if (String.IsNullOrWhiteSpace(local))
                local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (String.IsNullOrWhiteSpace(local) || local.Length < 3 || !Char.IsLetter(local[0])
                || local[1] != ':' || (local[2] != '\\' && local[2] != '/'))
                throw new IOException("Missing local profile directory.");
            return Path.Combine(Path.GetFullPath(local), "SkyUse", "runtimes");
        }
    }
    static string Folder(string platform) { return "python-" + Version + "-" + platform; }
    internal static string Address(string platform) {
        return "https://www.python.org/ftp/python/" + Version + "/" + Folder(platform) + ".zip";
    }

    internal static bool Works(string exe, string platform) {
        if (String.IsNullOrEmpty(exe) || !Path.IsPathRooted(exe) || exe.StartsWith(@"\\") || !File.Exists(exe))
            return false;
        // Don't run site hooks, create windows, resolve aliases, or bootstrap pip in a probe.
        string probe = "import sys,sysconfig,tkinter,venv,ensurepip,tomllib,ssl; " +
            "sys.exit(0 if sys.version_info[:2] in ((3,12),(3,13)) and " +
            "sysconfig.get_platform()=='" + (platform=="win32" ? platform : "win-"+platform) +
            "' and tkinter.Tcl().eval('info patchlevel') else 1)";
        try {
            var start = new ProcessStartInfo(exe, "-I -S -B -c \"" + probe + "\"");
            start.CreateNoWindow = true;
            start.UseShellExecute = false;
            start.WorkingDirectory = Path.GetDirectoryName(exe);
            using (var child=Process.Start(start)) {
                if (!child.WaitForExit(12000)) { child.Kill(); return false; }
                return child.ExitCode==0;
            }
        } catch (System.ComponentModel.Win32Exception) { return false; }
          catch (IOException) { return false; }
    }
    internal static string Find(string platform) {
        string privateExe = Path.Combine(Home, Folder(platform), "python.exe");
        if (Works(privateExe, platform)) return privateExe;
        foreach (var version in new[] {"3.13", "3.12"})
        foreach (var hive in new[] { Registry.CurrentUser, Registry.LocalMachine })
        foreach (var suffix in new[] { "-arm64", "", "-64", "-32" }) {
            using (var key = hive.OpenSubKey(@"Software\Python\PythonCore\"+version+suffix+@"\InstallPath")) {
                if (key==null) continue;
                var dir = key.GetValue("") as string;
                if (String.IsNullOrEmpty(dir)) continue;
                string exe=Path.Combine(dir, "python.exe");
                if (Works(exe, platform)) return exe;
            }
        }
        return null;
    }

    internal static MemoryStream Fetch(string platform, Action<int> progress) {
        ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
        var request = (HttpWebRequest)WebRequest.Create(Address(platform));
        request.AllowAutoRedirect = false;
        request.Timeout = request.ReadWriteTimeout = 45000;
        request.UserAgent = "SkyUse-Setup";
        using (var response = (HttpWebResponse)request.GetResponse())
        using (var stream = response.GetResponseStream()) {
            const int max = 96*1024*1024;
            if (response.StatusCode != HttpStatusCode.OK || response.ContentLength > max)
                throw new InvalidDataException();
            var data = new MemoryStream();
            var buf = new byte[65536];
            int read, last=-1;
            while ((read=stream.Read(buf,0,buf.Length))>0) {
                if (data.Length+read>max) throw new InvalidDataException();
                data.Write(buf,0,read);
                int percent = response.ContentLength>0 ? (int)(data.Length*100/response.ContentLength) : (int)(data.Length/1048576);
                if (last!=percent) { last=percent; progress(Math.Min(99,percent)); }
            }
            data.Position=0;
            return data;
        }
    }

    internal static string Extract(Stream archive, string sha, string root, string platform) {
        using (var hash=SHA256.Create()) {
            string actual=BitConverter.ToString(hash.ComputeHash(archive)).Replace("-", "");
            if (!String.Equals(actual, sha, StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException();
        }
        archive.Position=0;
        var target = Path.Combine(root,Folder(platform));
        var exe = Path.Combine(target,"python.exe");
        if (Works(exe,platform)) return exe;
        if (Directory.Exists(target)) throw new IOException("Existing runtime protected.");
        var temp = Path.Combine(root,".setup-"+Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(temp);
        try {
            using (var zip = new ZipArchive(archive,ZipArchiveMode.Read,true)) {
                long size=0;
                foreach (var entry in zip.Entries) {
                    var path = Path.GetFullPath(Path.Combine(temp,entry.FullName));
                    if (!path.StartsWith(temp+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase)
                        || entry.FullName.Contains(":") || (size+=entry.Length)>512L*1024*1024)
                        throw new InvalidDataException();
                    if (entry.Name.Length==0) { Directory.CreateDirectory(path); continue; }
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    using (var source=entry.Open())
                    using (var file=new FileStream(path,FileMode.CreateNew,FileAccess.Write))
                        source.CopyTo(file);
                }
            }
            if (!Works(Path.Combine(temp,"python.exe"),platform)) throw new InvalidDataException();
            Directory.Move(temp,target);
            return exe;
        } finally {
            if (Directory.Exists(temp) && Path.GetDirectoryName(Path.GetFullPath(temp))==Path.GetFullPath(root))
                Directory.Delete(temp,true);
        }
    }
}
