// Optional WPF interoperability fixture. Two windows, one process, identical labels.
// A local receipt records window handles and counters only. No desktop input.
using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Threading;

static class BackgroundPair {
    [DllImport("user32.dll")] static extern int GetWindowLong(IntPtr h, int index);
    [DllImport("user32.dll")] static extern int SetWindowLong(IntPtr h, int index, int style);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int w, int height, uint flags);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    static readonly IntPtr[] Handles = new IntPtr[2];
    static readonly int[] Counts = new int[2];
    static bool Activated;
    static readonly int Pid = Process.GetCurrentProcess().Id;

    static Window Build(int index) {
        var window = new Window {
            Title = "SkyUse WPF lab " + Pid + (index == 0 ? " A" : " B"),
            Width = 318, Height = 182, Top = 124, Left = 64 + 340 * index,
            ShowActivated = false, ShowInTaskbar = false, ResizeMode = ResizeMode.NoResize
        };
        var layout = new StackPanel { Margin = new Thickness(18) };
        var change = new Button { Content = "Compact layout", Height = 42 };
        var state = new Button { Content = "Default view", Height = 42, Margin = new Thickness(0, 12, 0, 0) };
        AutomationProperties.SetAutomationId(change, "LayoutOption");
        change.Click += delegate {
            Counts[index]++;
            state.Content = "Compact view";
        };
        layout.Children.Add(change);
        layout.Children.Add(state);
        window.Content = layout;
        window.SourceInitialized += delegate {
            var h = Handles[index] = new WindowInteropHelper(window).Handle;
            SetWindowLong(h, -20, GetWindowLong(h, -20) | 0x08000000);
            if ((GetWindowLong(h, -20) & 0x08000000) == 0)
                throw new InvalidOperationException("The fixture must never activate.");
        };
        window.Activated += delegate { Activated = true; };
        window.Show();
        // HWND_BOTTOM, no move, resize or activation. Keep both windows below user apps.
        if (!SetWindowPos(Handles[index], new IntPtr(1), 0, 0, 0, 0, 0x0053))
            throw new InvalidOperationException("Could not place fixture.");
        return window;
    }

    [STAThread]
    static int Main(string[] args) {
        if (args.Length != 1 || !Directory.Exists(args[0])) return 2;
        string folder = args[0];
        try {
            var app = new Application();
            Build(0);
            Build(1);
            var timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(50) };
            var age = Stopwatch.StartNew();
            string last = null, result = Path.Combine(folder, "result.json");
            timer.Tick += delegate {
                IntPtr foreground = GetForegroundWindow();
                if (foreground == Handles[0] || foreground == Handles[1]) Activated = true;
                string snapshot = "{\"window\":\"" + Handles[0] + "." + Pid +
                    "\",\"partner\":\"" + Handles[1] + "." + Pid + "\",\"presses\":" +
                    Counts[0] + ",\"other\":" + Counts[1] + ",\"activated\":" +
                    (Activated ? "true" : "false") + "}";
                if (snapshot != last) {
                    var staging = Path.Combine(folder, "result.part");
                    File.WriteAllText(staging, snapshot);
                    if (File.Exists(result)) File.Replace(staging, result, null);
                    else File.Move(staging, result);
                    last = snapshot;
                }
                if (Activated || File.Exists(Path.Combine(folder, "stop")) || age.Elapsed.TotalMinutes >= 4) {
                    timer.Stop();
                    app.Shutdown();
                }
            };
            timer.Start();
            return app.Run();
        } catch (Exception ex) {
            File.WriteAllText(Path.Combine(folder, "err.log"), ex.GetType().Name);
            return 1;
        }
    }
}
