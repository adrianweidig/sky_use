// An orphan WPF visual tree. No Window, Application, HwndSource, live UIA
// client, system event, keyboard, clipboard, simulated input or file action.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Automation.Peers;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Media.Imaging;

sealed class FormFixture
{
    const int Width=800, Height=540;
    readonly Grid surface=new Grid { Width=Width,Height=Height };
    readonly Canvas root=new Canvas();
    readonly Dictionary<FrameworkElement,string> names=new Dictionary<FrameworkElement,string>();
    readonly TextBox field=new TextBox();
    readonly CheckBox stock=new CheckBox();
    readonly RadioButton pickup=new RadioButton(), delivery=new RadioButton();
    readonly ScrollViewer scroll=new ScrollViewer();
    readonly TextBlock status=new TextBlock();
    readonly BinaryWriter output;
    readonly double scale;
    readonly bool english;
    readonly Brush ink=Colour("#102D41"), muted=Colour("#36586D"), faint=Colour("#C8D7E0");
    readonly Brush primary=Colour("#005F53");
    bool edit,marked,active;
    int peerCount;

    static Brush Colour(string hex) {
        return new SolidColorBrush((Color)ColorConverter.ConvertFromString(hex));
    }

    string T(string de,string en) { return english?en:de; }
    static void Check(bool ok) { if (!ok) throw new InvalidOperationException("fixture"); }

    void Put(FrameworkElement element,int x,int y,int w,int h) {
        element.Width=w;
        element.Height=h;
        Canvas.SetLeft(element,x);
        Canvas.SetTop(element,y);
        root.Children.Add(element);
    }

    void Label(string text,int x,int y,int w,int size,Brush brush) {
        var block=new TextBlock {Text=text,FontSize=size,Foreground=brush,
                                 FontWeight=size>22?FontWeights.SemiBold:FontWeights.Normal};
        Put(block,x,y,w,42);
    }

    void Register(Control child,string name) {
        child.FontSize=20;
        child.Foreground=ink;
        child.VerticalContentAlignment=VerticalAlignment.Center;
        AutomationProperties.SetName(child,name);
        names.Add(child,name);
    }

    Button Action(string text,int x,int y,int w,RoutedEventHandler run) {
        var b=new Button {Content=text,Background=Brushes.White,BorderBrush=faint};
        Register(b,text);
        b.Click+=run;
        Put(b,x,y,w,50);
        return b;
    }

    FormFixture(double factor,bool useEnglish,bool mirror,BinaryWriter writer) {
        output=writer;
        scale=factor;
        english=useEnglish;
        Check(factor>=1 && factor<=2);
        root.Width=Width; root.Height=Height;
        root.FlowDirection=mirror?FlowDirection.RightToLeft:FlowDirection.LeftToRight;
        surface.Children.Add(root);
        root.Background=Colour("#EEF4F6");
        TextElementSettings();
        Label(T("Materialliste","Supply list"),32,19,475,29,ink);
        Label(T("Lokaler Entwurf","Local draft"),558,27,213,18,muted);
        Put(new Border {Background=Brushes.White,CornerRadius=new CornerRadius(8)},25,81,750,361);
        Label(T("Artikel","Item"),44,94,260,18,muted);
        Label(T("Optionen","Options"),474,94,260,18,muted);
        field.Text=T("Suchbegriff","Search term");
        field.Padding=new Thickness(10,4,0,4);
        field.BorderBrush=Colour("#7392A6");
        Register(field,field.Text);
        Put(field,44,132,372,48);
        var items=new StackPanel();
        var labels=english?new[]{"Copy paper","Glue sticks","Plastic covers","Envelopes","Folders","Ink cartridges"}
                          :new[]{"Druckpapier","Klebestifte","Klarsichthüllen","Briefumschläge","Ordner","Tintenpatronen"};
        for (int i=0;i<labels.Length;i++) {
            var item=new Button {Content=labels[i],Height=51,BorderThickness=new Thickness(0),
                                 Padding=new Thickness(11,0,11,0),HorizontalContentAlignment=HorizontalAlignment.Left,
                                 Background=i%2==0?Colour("#F0F6FA"):Brushes.White};
            Register(item,labels[i]);
            item.Click+=Choose;
            items.Children.Add(item);
        }
        scroll.Content=items;
        scroll.VerticalScrollBarVisibility=ScrollBarVisibility.Hidden;
        scroll.HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled;
        scroll.CanContentScroll=false;
        Put(scroll,44,197,372,204);
        stock.Content=T("Auf Lager","In stock");
        pickup.Content=T("Abholung","Collection");
        delivery.Content=T("Lieferung","Delivery");
        pickup.GroupName=delivery.GroupName="fixture";
        Register(stock,stock.Content.ToString());
        Register(pickup,pickup.Content.ToString());
        Register(delivery,delivery.Content.ToString());
        Put(stock,476,126,262,44);
        Put(pickup,476,187,264,44);
        Put(delivery,476,237,264,44);
        pickup.IsChecked=true;
        var show=Action(T("Vorschau","Preview"),467,298,272,Preview);
        show.Background=primary;
        show.Foreground=Brushes.White;
        Action(T("Zurücksetzen","Reset form"),467,361,272,Clear);
        status.FontSize=23;
        status.Foreground=primary;
        status.FontWeight=FontWeights.SemiBold;
        Put(status,36,469,724,48);
        Status(T("Bereit","Ready"));
    }

    void TextElementSettings() {
        System.Windows.Documents.TextElement.SetFontFamily(root,new FontFamily("Segoe UI"));
        TextOptions.SetTextFormattingMode(root,TextFormattingMode.Display);
    }

    void Status(string text) { status.Text=text; }

    void Choose(object sender,RoutedEventArgs args) {
        marked=true;
        active=false;
        Status(T("Gewählt","Selected")+"   "+names[(FrameworkElement)sender]);
    }

    void Preview(object sender,RoutedEventArgs args) {
        Check(marked && stock.IsChecked==true && delivery.IsChecked==true
              && field.Text==T("Büro","Office"));
        active=true;
        Status(T("Vorschau bereit","Preview ready"));
    }

    void Clear(object sender,RoutedEventArgs args) {
        Check(active);
        active=false; marked=false;
        field.Text=names[field]; stock.IsChecked=false;
        pickup.IsChecked=true; delivery.IsChecked=false;
        scroll.ScrollToTop();
        Status(T("Formular geleert","Form cleared"));
    }

    void Paint() {
        Check(PresentationSource.FromVisual(root)==null);
        surface.Measure(new Size(Width,Height));
        surface.Arrange(new Rect(0,0,Width,Height));
        surface.UpdateLayout();
        peerCount=0;
        var controls=new StringBuilder();
        foreach (var row in names) {
            var peer=UIElementAutomationPeer.CreatePeerForElement(row.Key);
            Check(peer!=null && peer.GetName()==row.Value && peer.IsEnabled());
            peerCount++;
            var child=row.Key;
            var box=child.TransformToAncestor(surface).TransformBounds(
                    new Rect(0,0,child.ActualWidth,child.ActualHeight));
            if (scroll.IsAncestorOf(child))
                box.Intersect(scroll.TransformToAncestor(surface).TransformBounds(
                        new Rect(0,0,scroll.ActualWidth,scroll.ActualHeight)));
            if (box.IsEmpty || Math.Min(box.Width,box.Height)<4) continue;
            string role=peer.GetAutomationControlType().ToString();
            controls.AppendFormat(CultureInfo.InvariantCulture,"{0}\t{1}\t{2}\t{3}\t{4}\t{5}\n",
                role,Math.Round(box.X*scale),Math.Round(box.Y*scale),
                Math.Round(box.Width*scale),Math.Round(box.Height*scale),peer.GetName());
        }
        int w=(int)Math.Round(scale*Width), h=(int)Math.Round(scale*Height);
        var image=new RenderTargetBitmap(w,h,96*scale,96*scale,PixelFormats.Pbgra32);
        image.Render(surface);
        var bytes=new byte[w*h*4];
        image.CopyPixels(bytes,w*4,0);
        Check(PresentationSource.FromVisual(root)==null);
        output.Write(bytes.Length);
        output.Write(peerCount);
        byte[] fields=Encoding.UTF8.GetBytes(controls.ToString());
        output.Write(fields.Length);
        output.Write(fields);
        output.Write(bytes);
        output.Flush();
    }

    FrameworkElement Hit(int x,int y) {
        var hit=VisualTreeHelper.HitTest(surface,new Point(x/scale,y/scale));
        Check(hit!=null);
        for (DependencyObject v=hit.VisualHit; v!=null; v=VisualTreeHelper.GetParent(v)) {
            var e=v as FrameworkElement;
            if (e!=null && names.ContainsKey(e)) return e;
        }
        throw new InvalidOperationException("outside_control");
    }

    void Change(string request) {
        string[] fields=request.Split(' ');
        if (fields.Length==1 && fields[0]=="all") {
            Check(edit);
            field.SelectAll();
            Check(field.SelectionLength==field.Text.Length);
            Status(T("Alles markiert","All selected"));
            return;
        }
        if (fields.Length==2 && fields[0]=="replace") {
            string value=Encoding.UTF8.GetString(Convert.FromBase64String(fields[1]));
            Check(edit && value==T("Büro","Office") && field.SelectionLength==field.Text.Length);
            field.SelectedText=value;
            Check(field.Text==value);
            Status(T("Eingabe geprüft","Value checked"));
            return;
        }
        Check(fields.Length==3 && (fields[0]=="click" || fields[0]=="scroll"));
        var control=Hit(Int32.Parse(fields[1]),Int32.Parse(fields[2]));
        edit=false;
        if (fields[0]=="scroll") {
            Check(scroll.IsAncestorOf(control) && scroll.ScrollableHeight>0);
            scroll.ScrollToBottom();
            Status(T("Weitere Artikel","More items"));
        } else if (control==field) {
            edit=true;
            Status(T("Suchfeld aktiv","Search active"));
        } else if (control==stock) {
            stock.IsChecked=stock.IsChecked!=true;
            Status(T("Bestand geprüft","Stock checked"));
        } else if (control==delivery || control==pickup) {
            pickup.IsChecked=(control==pickup);
            delivery.IsChecked=(control==delivery);
            Status(control==delivery?T("Versand gewählt","Shipping selected"):T("Abholung gewählt","Pickup selected"));
        } else {
            var button=control as Button;
            Check(button!=null);
            button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent,button));
        }
    }

    [STAThread]
    public static int Main(string[] args) {
        try {
            Check(Console.IsInputRedirected && Console.IsOutputRedirected && args.Length==3);
            var app=new FormFixture(Double.Parse(args[0],CultureInfo.InvariantCulture),args[1]=="en",
                                    args[2]=="mirror",new BinaryWriter(Console.OpenStandardOutput()));
            app.Paint();
            for(int i=0;i<64;i++) {
                string request=Console.ReadLine();
                if (request==null || request=="end") return 0;
                Check(request.Length<160);
                app.Change(request);
                app.Paint();
            }
            return 3;
        } catch(Exception error) {
            Console.Error.WriteLine(error.GetType().Name+" "+error.Message);
            return 2;
        }
    }
}
