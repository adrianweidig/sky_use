// The only window required before Python is present. Network access starts
// in the affirmative button's handler. Closing or declining is a clean exit.
using System;
using System.IO;
using System.Diagnostics;
using System.Reflection;
using System.Drawing;
using System.Globalization;
using System.Threading.Tasks;
using System.Windows.Forms;
using System.Runtime.InteropServices;

internal sealed class SkyUseSetup : Form
{
    static bool German = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName=="de";
    static string T(string de,string en) { return German ? de : en; }
    readonly string platform;
    readonly Label state = new Label();
    readonly Button get = new Button();
    readonly Button cancel = new Button();
    readonly ProgressBar bar = new ProgressBar();
    bool busy;
    internal string Interpreter;

    void Caption(string value,int y,int height, float size, Color ink, bool bold) {
        var label = new Label {Text=value, Location=new Point(28,y), Size=new Size(500,height),
            ForeColor=ink, Font=new Font("Segoe UI",size,bold ? FontStyle.Bold:FontStyle.Regular),UseMnemonic=false};
        Controls.Add(label);
    }
    SkyUseSetup(string machine) {
        platform=machine;
        Text="SkyUse Setup";
        Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Font=new Font("Segoe UI",10F);
        FormBorderStyle=FormBorderStyle.FixedDialog;
        MaximizeBox=false;
        StartPosition=FormStartPosition.CenterScreen;
        BackColor=Color.FromArgb(12,18,33);
        ForeColor=Color.FromArgb(245,248,255);
        var faded=Color.FromArgb(187,203,225);
        var pink=Color.FromArgb(255,131,186);
        SuspendLayout();
        AutoScaleDimensions=new SizeF(96,96);
        AutoScaleMode=AutoScaleMode.Dpi;
        ClientSize=new Size(560,347);
        Caption(T("SkyUse vorbereiten","Prepare SkyUse"),20,40,17F,ForeColor,true);
        Caption(T("Alle drei Komponenten benötigen Python. SkyUse richtet es nur für dein Benutzerkonto ein. Andere Programme bleiben unverändert.",
                  "All three components need Python. SkyUse will set up a private copy for this account, without changing your other apps."),69,63,10.5F,faded,false);
        Caption("Python "+SkyUseRuntime.Version+"  ("+machine+")",141,30,12F,ForeColor,true);
        string size=machine=="amd64" ? "31.2 MB" : machine=="arm64" ? "30.3 MB" : "29.6 MB";
        if (German) size=size.Replace(".",",");
        Caption(T("Download von www.python.org (","Download from www.python.org (")+size+")",173,28,10F,faded,false);
        state.SetBounds(28,212,504,54); state.ForeColor=faded;
        state.Text=T("Im nächsten Schritt wählst du die Komponenten. Weitere Downloads bestätigst du dort.",
                     "Next, choose your components and review any additional downloads.");
        Controls.Add(state);
        bar.SetBounds(30,270,500,5); bar.Visible=false; Controls.Add(bar);
        get.SetBounds(276,283,254,42); get.FlatStyle=FlatStyle.Flat; get.FlatAppearance.BorderSize=0;
        get.BackColor=pink; get.ForeColor=BackColor; get.Font=new Font(Font,FontStyle.Bold);
        get.Text=T("Python herunterladen","Download Python");
        get.Click+=async (sender,ev)=>await Prepare();
        cancel.SetBounds(145,283,120,42); cancel.FlatStyle=FlatStyle.Flat; cancel.FlatAppearance.BorderSize=0;
        cancel.Text=T("Abbrechen","Cancel"); cancel.DialogResult=DialogResult.Cancel;
        Controls.Add(cancel); Controls.Add(get);
        CancelButton=cancel; ActiveControl=cancel;
        FormClosing+=(sender,e)=>{if(busy && e.CloseReason==CloseReason.UserClosing)e.Cancel=true;};
        ResumeLayout(true);
    }

    async Task Prepare() {
        if(busy) return;
        busy=true;
        get.Enabled=cancel.Enabled=false;
        state.Text=T("Python wird heruntergeladen …","Downloading Python…");
        bar.Visible=true; bar.Value=0;
        try {
            Interpreter = await Task.Run(()=>{
                using (var data=SkyUseRuntime.Fetch(platform,p=>BeginInvoke((Action)(()=>bar.Value=p)))) {
                    BeginInvoke((Action)(()=>state.Text=T("Download prüfen und Python einrichten …","Checking the download and setting up Python…")));
                    return SkyUseRuntime.Extract(data,SkyUseRuntime.Hash(platform),SkyUseRuntime.Home,platform);
                }
            });
            busy=false; DialogResult=DialogResult.OK;
        } catch(Exception error) {
            state.Text=error is InvalidDataException ?
                T("Die Laufzeit konnte nicht verifiziert werden. Versuche es erneut.","The runtime could not be verified. Please retry.") :
                T("Prüfe Internetverbindung und freien Speicher. Dann erneut versuchen.","Check your internet connection and free space, then try again.");
            get.Text=T("Erneut versuchen","Retry");
            bar.Visible=busy=false; get.Enabled=cancel.Enabled=true;
        }
    }

    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [STAThread]
    static int Main(string[] args)
    {
        bool verify = args.Length == 1 && args[0] == "--verify";
        if (args.Length != 0 && !verify) return 2;
        try {
            string platform = SkyUseRuntime.Platform();
            string python = SkyUseRuntime.Find(platform);
            if (python==null) {
                if(verify) return 3;
                SetProcessDPIAware();
                Application.EnableVisualStyles();
                using (var setup=new SkyUseSetup(platform)) {
                    if (setup.ShowDialog()!=DialogResult.OK) return 0;
                    python=setup.Interpreter;
                }
            }
            string file = Path.Combine(Path.GetTempPath(), "SkyUse-" + Guid.NewGuid().ToString("N") + ".pyz");
            using (var source = Assembly.GetExecutingAssembly().GetManifestResourceStream("setup.pyz"))
            using (var stream = new FileStream(file, FileMode.CreateNew, FileAccess.ReadWrite, FileShare.Read))
            {
                try
                {
                    source.CopyTo(stream);
                    stream.Flush();
                    var start = new ProcessStartInfo(python, "-I -B -X utf8 \"" + file + "\"" + (verify ? " --verify" : ""));
                    start.UseShellExecute = false;
                    start.CreateNoWindow = true;
                    start.WorkingDirectory = Path.GetDirectoryName(python);
                    using (var child = Process.Start(start))
                    {
                        child.WaitForExit();
                        if (!verify && child.ExitCode != 0)
                            MessageBox.Show(T("Die Installation ist fehlgeschlagen. Prüfe das Installationspaket.","Setup could not finish. Check the setup package."), "SkyUse");
                        return child.ExitCode;
                    }
                }
                finally
                {
                    stream.Close();
                    File.Delete(file);
                }
            }
        }
        catch (Exception)
        {
            if (!verify) MessageBox.Show(T("SkyUse konnte das Setup nicht starten. Prüfe den temporären Ordner.","SkyUse could not start Setup. Check the temporary folder."), "SkyUse");
            return 1;
        }
    }
}
