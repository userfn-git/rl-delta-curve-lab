// RL Delta-Curve Lab v2.0.0 - Native Windows DirectX GPU UI & Transparent HUD Overlay
// Out-of-process WPF Direct3D hardware rendering (ZERO DLL injection, ZERO game hooks, ZERO Admin).
// Strictly C# 5.0 and pure 7-bit ASCII for zero-download .NET Framework 4.x csc.exe compilation.

using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Shapes;
using System.Windows.Threading;

namespace RLDeltaDxHud
{
    public class HudWindow : Window
    {
        private const int GWL_EXSTYLE = -20;
        private const int WS_EX_TRANSPARENT = 0x00000020;

        [DllImport("user32.dll")]
        private static extern int GetWindowLong(IntPtr hWnd, int nIndex);

        [DllImport("user32.dll")]
        private static extern int SetWindowLong(IntPtr hWnd, int nIndex, int dwNewLong);

        private readonly string _baseUrl;
        private readonly bool _startHud;
        private readonly JavaScriptSerializer _json;
        private readonly List<double> _dtHist;
        private readonly List<double> _d1Hist;
        private volatile bool _running;
        private Thread _sseThread;
        private bool _syncedOnce;
        private bool _updatingUi;
        private bool _engineOn;
        private bool _hudMode;
        private bool _clickThrough;
        private long _lastRenderTicks;

        private Brush _bgBrush;
        private Brush _cardBrush;
        private Brush _borderBrush;
        private Brush _fgBrush;
        private Brush _mutedBrush;
        private Brush _accentBrush;
        private Brush _goodBrush;
        private Brush _warnBrush;
        private Brush _badBrush;

        private Grid _rootGrid;
        private Border _headerPanel;
        private Border _controlsPanel;
        private Border _statusBanner;
        private Grid _canvasGrid;
        private Border _hudStrip;

        private TextBlock _titleText;
        private TextBlock _dxTierText;
        private TextBlock _statusPill;
        private TextBlock _taInputText;
        private TextBlock _replayText;
        private TextBlock _hudStripText;

        private ComboBox _modeBox;
        private ComboBox _curveBox;
        private ComboBox _maneuverBox;
        private Slider _dzSlider;
        private Slider _expSlider;
        private Slider _spdKSlider;
        private Slider _tauSlider;
        private TextBlock _dzVal;
        private TextBlock _expVal;
        private TextBlock _spdKVal;
        private TextBlock _tauVal;
        private TextBlock _expLabel;

        private Button _engineBtn;
        private Button _exportBtn;
        private Button _scanBtn;
        private Button _refillBtn;
        private Button _hudBtn;
        private Button _topmostBtn;
        private Button _clickThroughBtn;

        private Canvas _curveCanvas;
        private Canvas _polarCanvas;
        private Canvas _dtCanvas;
        private Canvas _physicsCanvas;

        private TextBlock _curveBadge;
        private TextBlock _coneBadge;
        private TextBlock _hzBadge;
        private TextBlock _physBadge;

        private Dictionary<string, object> _latestState;

        public HudWindow(string baseUrl, bool startHud)
        {
            _baseUrl = baseUrl.TrimEnd('/');
            _startHud = startHud;
            _json = new JavaScriptSerializer();
            _json.MaxJsonLength = 4 * 1024 * 1024;
            _dtHist = new List<double>();
            _d1Hist = new List<double>();
            _engineOn = true;
            _hudMode = false;
            _clickThrough = false;
            _syncedOnce = false;
            _updatingUi = false;
            _lastRenderTicks = 0;

            _bgBrush = FrozenBrush(13, 17, 23, 255);
            _cardBrush = FrozenBrush(22, 27, 34, 245);
            _borderBrush = FrozenBrush(48, 54, 61, 255);
            _fgBrush = FrozenBrush(230, 237, 243, 255);
            _mutedBrush = FrozenBrush(139, 148, 158, 255);
            _accentBrush = FrozenBrush(56, 189, 248, 255);
            _goodBrush = FrozenBrush(34, 197, 94, 255);
            _warnBrush = FrozenBrush(245, 158, 11, 255);
            _badBrush = FrozenBrush(239, 68, 68, 255);

            Title = "RL Delta-Curve Lab v2.0.0 - DirectX GPU Scope";
            Width = 1120;
            Height = 760;
            MinWidth = 760;
            MinHeight = 520;
            Background = _bgBrush;
            Foreground = _fgBrush;
            AllowsTransparency = false;
            WindowStyle = WindowStyle.SingleBorderWindow;
            ResizeMode = ResizeMode.CanResize;
            Topmost = false;

            BuildUi();

            Loaded += OnWindowLoaded;
            Closing += OnWindowClosing;
            SizeChanged += delegate(object s, SizeChangedEventArgs e)
            {
                if (_latestState != null)
                {
                    RenderAll(_latestState);
                }
            };
        }

        private static SolidColorBrush FrozenBrush(byte r, byte g, byte b, byte a)
        {
            SolidColorBrush br = new SolidColorBrush(Color.FromArgb(a, r, g, b));
            br.Freeze();
            return br;
        }

        private void BuildUi()
        {
            _rootGrid = new Grid();
            _rootGrid.Margin = new Thickness(10);
            _rootGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            _rootGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            _rootGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            _rootGrid.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
            _rootGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            Content = _rootGrid;

            // Header bar
            _headerPanel = new Border
            {
                Background = _cardBrush,
                BorderBrush = _borderBrush,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(8),
                Padding = new Thickness(10, 7, 10, 7),
                Margin = new Thickness(0, 0, 0, 8)
            };
            DockPanel headerDock = new DockPanel();
            StackPanel leftHead = new StackPanel { Orientation = Orientation.Horizontal };
            _titleText = new TextBlock
            {
                Text = "RL Delta-Curve Lab v2.0.0",
                FontSize = 16,
                FontWeight = FontWeights.Bold,
                Foreground = _fgBrush,
                VerticalAlignment = VerticalAlignment.Center,
                Margin = new Thickness(0, 0, 10, 0)
            };
            int tier = RenderCapability.Tier >> 16;
            _dxTierText = new TextBlock
            {
                Text = "DirectX GPU Tier " + tier.ToString(CultureInfo.InvariantCulture),
                FontSize = 11,
                Foreground = _accentBrush,
                VerticalAlignment = VerticalAlignment.Center,
                Margin = new Thickness(0, 0, 10, 0)
            };
            _statusPill = new TextBlock
            {
                Text = "connecting...",
                FontSize = 11,
                Foreground = _mutedBrush,
                VerticalAlignment = VerticalAlignment.Center
            };
            leftHead.Children.Add(_titleText);
            leftHead.Children.Add(_dxTierText);
            leftHead.Children.Add(_statusPill);
            DockPanel.SetDock(leftHead, Dock.Left);
            headerDock.Children.Add(leftHead);

            StackPanel rightBtns = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right };
            _hudBtn = MakeButton("HUD Overlay", OnToggleHud);
            _topmostBtn = MakeButton("Topmost: OFF", OnToggleTopmost);
            _clickThroughBtn = MakeButton("Click-Through: OFF", OnToggleClickThrough);
            rightBtns.Children.Add(_hudBtn);
            rightBtns.Children.Add(_topmostBtn);
            rightBtns.Children.Add(_clickThroughBtn);
            headerDock.Children.Add(rightBtns);
            _headerPanel.Child = headerDock;
            Grid.SetRow(_headerPanel, 0);
            _rootGrid.Children.Add(_headerPanel);

            // Controls panel
            _controlsPanel = new Border
            {
                Background = _cardBrush,
                BorderBrush = _borderBrush,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(8),
                Padding = new Thickness(10, 8, 10, 8),
                Margin = new Thickness(0, 0, 0, 8)
            };
            WrapPanel controls = new WrapPanel { Orientation = Orientation.Horizontal };

            controls.Children.Add(MakeLabel("Mode"));
            _modeBox = MakeCombo(new string[] { "live", "auto", "xinput", "kbm", "sim" }, "live");
            _modeBox.SelectionChanged += delegate(object s, SelectionChangedEventArgs e)
            {
                if (_updatingUi) return;
                string m = _modeBox.SelectedItem as string;
                if (m != null)
                {
                    _maneuverBox.IsEnabled = (m == "sim");
                    PostJson("/api/config", "{\"mode\":\"" + m + "\"}");
                }
            };
            controls.Children.Add(_modeBox);

            controls.Children.Add(MakeLabel("Equation"));
            _curveBox = MakeCombo(new string[] { "speed_exp", "exponential", "power", "s_curve", "dual_zone", "cubic_bezier", "newton_poly" }, "speed_exp");
            _curveBox.SelectionChanged += delegate(object s, SelectionChangedEventArgs e)
            {
                if (_updatingUi) return;
                string f = _curveBox.SelectedItem as string;
                if (f != null)
                {
                    UpdateExpSliderRange(f);
                    PostJson("/api/config", "{\"family\":\"" + f + "\"}");
                }
            };
            controls.Children.Add(_curveBox);

            controls.Children.Add(MakeLabel("Sim Scenario"));
            _maneuverBox = MakeCombo(new string[] { "speedflip", "supersonic_drift", "micro_dribble", "half_flip", "full_sweep" }, "speedflip");
            _maneuverBox.IsEnabled = false;
            _maneuverBox.SelectionChanged += delegate(object s, SelectionChangedEventArgs e)
            {
                if (_updatingUi) return;
                string mv = _maneuverBox.SelectedItem as string;
                if (mv != null)
                {
                    PostJson("/api/config", "{\"maneuver\":\"" + mv + "\"}");
                }
            };
            controls.Children.Add(_maneuverBox);

            _dzSlider = MakeSlider(0.0, 0.40, 0.01, 0.05, 80);
            _dzVal = MakeValueText("0.05");
            _dzSlider.ValueChanged += delegate(object s, RoutedPropertyChangedEventArgs<double> e)
            {
                _dzVal.Text = FormatDouble(_dzSlider.Value, "F2");
                if (!_updatingUi) PostJson("/api/config", "{\"deadzone\":" + FormatDouble(_dzSlider.Value, "F3") + "}");
            };
            controls.Children.Add(MakeLabel("DZ"));
            controls.Children.Add(_dzSlider);
            controls.Children.Add(_dzVal);

            _expLabel = MakeLabel("k / Exp");
            _expSlider = MakeSlider(-6.0, 6.0, 0.1, 2.5, 90);
            _expVal = MakeValueText("2.50");
            _expSlider.ValueChanged += delegate(object s, RoutedPropertyChangedEventArgs<double> e)
            {
                _expVal.Text = FormatDouble(_expSlider.Value, "F2");
                if (_updatingUi) return;
                string fam = _curveBox.SelectedItem as string;
                string field = (fam == "power" || fam == "s_curve") ? "exponent" : "exp_k";
                PostJson("/api/config", "{\"" + field + "\":" + FormatDouble(_expSlider.Value, "F3") + "}");
            };
            controls.Children.Add(_expLabel);
            controls.Children.Add(_expSlider);
            controls.Children.Add(_expVal);

            _spdKSlider = MakeSlider(-4.0, 6.0, 0.1, 2.5, 80);
            _spdKVal = MakeValueText("2.50");
            _spdKSlider.ValueChanged += delegate(object s, RoutedPropertyChangedEventArgs<double> e)
            {
                _spdKVal.Text = FormatDouble(_spdKSlider.Value, "F2");
                if (!_updatingUi) PostJson("/api/config", "{\"speed_coupling\":" + FormatDouble(_spdKSlider.Value, "F3") + "}");
            };
            controls.Children.Add(MakeLabel("k(v)"));
            controls.Children.Add(_spdKSlider);
            controls.Children.Add(_spdKVal);

            _tauSlider = MakeSlider(0.0, 60.0, 1.0, 0.0, 80);
            _tauVal = MakeValueText("0");
            _tauSlider.ValueChanged += delegate(object s, RoutedPropertyChangedEventArgs<double> e)
            {
                _tauVal.Text = FormatDouble(_tauSlider.Value, "F0");
                if (!_updatingUi) PostJson("/api/config", "{\"tau_ms\":" + FormatDouble(_tauSlider.Value, "F1") + "}");
            };
            controls.Children.Add(MakeLabel("Tau ms"));
            controls.Children.Add(_tauSlider);
            controls.Children.Add(_tauVal);

            _engineBtn = MakeButton("Engine: ON", OnToggleEngine);
            _engineBtn.BorderBrush = _goodBrush;
            _exportBtn = MakeButton("Export LUT + INI", delegate(object s, RoutedEventArgs e) { PostJson("/api/export-lut", "{}"); });
            _scanBtn = MakeButton("Scan Replays", delegate(object s, RoutedEventArgs e) { PostJson("/api/replays/scan", "{}"); });
            _refillBtn = MakeButton("Refill Boost", delegate(object s, RoutedEventArgs e) { PostJson("/api/config", "{\"refill_boost\":true}"); });
            controls.Children.Add(_engineBtn);
            controls.Children.Add(_exportBtn);
            controls.Children.Add(_scanBtn);
            controls.Children.Add(_refillBtn);

            _controlsPanel.Child = controls;
            Grid.SetRow(_controlsPanel, 1);
            _rootGrid.Children.Add(_controlsPanel);

            // TAInput.ini & Replay Pipeline status banner
            _statusBanner = new Border
            {
                Background = _cardBrush,
                BorderBrush = _borderBrush,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(8),
                Padding = new Thickness(10, 6, 10, 6),
                Margin = new Thickness(0, 0, 0, 8)
            };
            StackPanel bannerStack = new StackPanel();
            _taInputText = new TextBlock
            {
                Text = "TAInput.ini: waiting for telemetry...",
                FontFamily = new FontFamily("Consolas"),
                FontSize = 11.5,
                Foreground = _fgBrush
            };
            _replayText = new TextBlock
            {
                Text = "Replay Pipeline: waiting for telemetry...",
                FontFamily = new FontFamily("Consolas"),
                FontSize = 11.5,
                Foreground = _mutedBrush,
                Margin = new Thickness(0, 2, 0, 0)
            };
            bannerStack.Children.Add(_taInputText);
            bannerStack.Children.Add(_replayText);
            _statusBanner.Child = bannerStack;
            Grid.SetRow(_statusBanner, 2);
            _rootGrid.Children.Add(_statusBanner);

            // 2x2 DirectX vector scope grid
            _canvasGrid = new Grid();
            _canvasGrid.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
            _canvasGrid.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
            _canvasGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            _canvasGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });

            _curveCanvas = new Canvas { Background = FrozenBrush(11, 15, 20, 255), ClipToBounds = true };
            _polarCanvas = new Canvas { Background = FrozenBrush(11, 15, 20, 255), ClipToBounds = true };
            _dtCanvas = new Canvas { Background = FrozenBrush(11, 15, 20, 255), ClipToBounds = true };
            _physicsCanvas = new Canvas { Background = FrozenBrush(11, 15, 20, 255), ClipToBounds = true };

            _curveBadge = MakeBadge("k_eff 0.00");
            _coneBadge = MakeBadge("OUT");
            _hzBadge = MakeBadge("0 Hz");
            _physBadge = MakeBadge("GROUND");

            AddCard(_canvasGrid, 0, 0, "Response Curve f(x, v)", _curveBadge, _curveCanvas);
            AddCard(_canvasGrid, 0, 1, "2D Polar Stick & 30-42 deg Cone", _coneBadge, _polarCanvas);
            AddCard(_canvasGrid, 1, 0, "Fixed-Scale dt [0..12ms] & d/dt [-25..+25]", _hzBadge, _dtCanvas);
            AddCard(_canvasGrid, 1, 1, "RL Physics: Air omega (5.5) / Boost / Lift", _physBadge, _physicsCanvas);

            Grid.SetRow(_canvasGrid, 3);
            _rootGrid.Children.Add(_canvasGrid);

            // Compact translucent HUD strip (shown only in HUD Overlay mode)
            _hudStrip = new Border
            {
                Background = FrozenBrush(11, 15, 20, 195),
                BorderBrush = _accentBrush,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(8),
                Padding = new Thickness(12, 8, 12, 8),
                Visibility = Visibility.Collapsed
            };
            _hudStripText = new TextBlock
            {
                FontFamily = new FontFamily("Consolas"),
                FontSize = 13,
                Foreground = _fgBrush,
                Text = "RL Delta-Curve Lab HUD (DirectX GPU) - connecting..."
            };
            _hudStrip.Child = _hudStripText;
            Grid.SetRow(_hudStrip, 4);
            _rootGrid.Children.Add(_hudStrip);
        }

        private void AddCard(Grid parent, int row, int col, string title, TextBlock badge, Canvas canvas)
        {
            Border card = new Border
            {
                Background = _cardBrush,
                BorderBrush = _borderBrush,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(8),
                Padding = new Thickness(8),
                Margin = new Thickness(4)
            };
            Grid g = new Grid();
            g.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            g.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });

            DockPanel head = new DockPanel { Margin = new Thickness(0, 0, 0, 6) };
            TextBlock tb = new TextBlock
            {
                Text = title,
                FontSize = 12,
                FontWeight = FontWeights.SemiBold,
                Foreground = _fgBrush
            };
            DockPanel.SetDock(tb, Dock.Left);
            head.Children.Add(tb);
            DockPanel.SetDock(badge, Dock.Right);
            badge.HorizontalAlignment = HorizontalAlignment.Right;
            head.Children.Add(badge);

            Grid.SetRow(head, 0);
            g.Children.Add(head);

            Border wrap = new Border
            {
                BorderBrush = _borderBrush,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(5),
                Child = canvas
            };
            Grid.SetRow(wrap, 1);
            g.Children.Add(wrap);
            card.Child = g;
            Grid.SetRow(card, row);
            Grid.SetColumn(card, col);
            parent.Children.Add(card);
        }

        private TextBlock MakeBadge(string text)
        {
            return new TextBlock
            {
                Text = text,
                FontFamily = new FontFamily("Consolas"),
                FontSize = 11,
                Foreground = _accentBrush
            };
        }

        private TextBlock MakeLabel(string text)
        {
            return new TextBlock
            {
                Text = text,
                Foreground = _mutedBrush,
                FontSize = 11.5,
                VerticalAlignment = VerticalAlignment.Center,
                Margin = new Thickness(6, 0, 4, 0)
            };
        }

        private TextBlock MakeValueText(string text)
        {
            return new TextBlock
            {
                Text = text,
                FontFamily = new FontFamily("Consolas"),
                FontSize = 11.5,
                Foreground = _fgBrush,
                VerticalAlignment = VerticalAlignment.Center,
                Width = 36,
                Margin = new Thickness(3, 0, 6, 0)
            };
        }

        private ComboBox MakeCombo(string[] items, string selected)
        {
            ComboBox cb = new ComboBox
            {
                Width = 104,
                Margin = new Thickness(0, 2, 6, 2),
                VerticalAlignment = VerticalAlignment.Center
            };
            for (int i = 0; i < items.Length; i++)
            {
                cb.Items.Add(items[i]);
            }
            cb.SelectedItem = selected;
            return cb;
        }

        private Slider MakeSlider(double min, double max, double step, double val, double width)
        {
            return new Slider
            {
                Minimum = min,
                Maximum = max,
                SmallChange = step,
                LargeChange = step * 5.0,
                Value = val,
                Width = width,
                VerticalAlignment = VerticalAlignment.Center
            };
        }

        private Button MakeButton(string text, RoutedEventHandler handler)
        {
            Button btn = new Button
            {
                Content = text,
                Padding = new Thickness(8, 3, 8, 3),
                Margin = new Thickness(4, 2, 0, 2),
                Background = FrozenBrush(31, 41, 55, 255),
                Foreground = _fgBrush,
                BorderBrush = _borderBrush,
                BorderThickness = new Thickness(1),
                FontSize = 11.5
            };
            btn.Click += handler;
            return btn;
        }

        private void UpdateExpSliderRange(string family)
        {
            bool prev = _updatingUi;
            _updatingUi = true;
            if (family == "power" || family == "s_curve")
            {
                _expLabel.Text = "Exp";
                _expSlider.Minimum = 0.25;
                _expSlider.Maximum = 3.0;
                _expSlider.SmallChange = 0.05;
            }
            else
            {
                _expLabel.Text = "k";
                _expSlider.Minimum = -6.0;
                _expSlider.Maximum = 6.0;
                _expSlider.SmallChange = 0.1;
            }
            _updatingUi = prev;
        }

        private void OnWindowLoaded(object sender, RoutedEventArgs e)
        {
            if (_startHud)
            {
                SetHudMode(true);
            }
            _running = true;
            _sseThread = new Thread(SseLoop);
            _sseThread.IsBackground = true;
            _sseThread.Name = "rl-dx-sse";
            _sseThread.Start();
        }

        private void OnWindowClosing(object sender, System.ComponentModel.CancelEventArgs e)
        {
            _running = false;
        }

        private void OnToggleEngine(object sender, RoutedEventArgs e)
        {
            bool next = !_engineOn;
            PostJson("/api/engine", "{\"enabled\":" + (next ? "true" : "false") + "}");
        }

        private void OnToggleHud(object sender, RoutedEventArgs e)
        {
            SetHudMode(!_hudMode);
        }

        private void SetHudMode(bool enabled)
        {
            _hudMode = enabled;
            if (_hudMode)
            {
                _controlsPanel.Visibility = Visibility.Collapsed;
                _statusBanner.Visibility = Visibility.Collapsed;
                _canvasGrid.Visibility = Visibility.Collapsed;
                _hudStrip.Visibility = Visibility.Visible;
                _hudBtn.Content = "Full Lab";
                Topmost = true;
                _topmostBtn.Content = "Topmost: ON";
                Height = 115;
                Width = 860;
                Background = FrozenBrush(11, 15, 20, 210);
            }
            else
            {
                _controlsPanel.Visibility = Visibility.Visible;
                _statusBanner.Visibility = Visibility.Visible;
                _canvasGrid.Visibility = Visibility.Visible;
                _hudStrip.Visibility = Visibility.Collapsed;
                _hudBtn.Content = "HUD Overlay";
                Height = 760;
                Width = 1120;
                Background = _bgBrush;
            }
        }

        private void OnToggleTopmost(object sender, RoutedEventArgs e)
        {
            Topmost = !Topmost;
            _topmostBtn.Content = Topmost ? "Topmost: ON" : "Topmost: OFF";
        }

        private void OnToggleClickThrough(object sender, RoutedEventArgs e)
        {
            _clickThrough = !_clickThrough;
            try
            {
                WindowInteropHelper helper = new WindowInteropHelper(this);
                IntPtr hwnd = helper.Handle;
                if (hwnd != IntPtr.Zero)
                {
                    int exStyle = GetWindowLong(hwnd, GWL_EXSTYLE);
                    if (_clickThrough)
                    {
                        SetWindowLong(hwnd, GWL_EXSTYLE, exStyle | WS_EX_TRANSPARENT);
                    }
                    else
                    {
                        SetWindowLong(hwnd, GWL_EXSTYLE, exStyle & (~WS_EX_TRANSPARENT));
                    }
                }
            }
            catch
            {
                _clickThrough = false;
            }
            _clickThroughBtn.Content = _clickThrough ? "Click-Through: ON" : "Click-Through: OFF";
        }

        private void PostJson(string path, string body)
        {
            ThreadPool.QueueUserWorkItem(delegate(object state)
            {
                try
                {
                    HttpWebRequest req = (HttpWebRequest)WebRequest.Create(_baseUrl + path);
                    req.Method = "POST";
                    req.ContentType = "application/json";
                    req.Timeout = 3000;
                    byte[] bytes = Encoding.UTF8.GetBytes(body);
                    req.ContentLength = bytes.Length;
                    using (Stream s = req.GetRequestStream())
                    {
                        s.Write(bytes, 0, bytes.Length);
                    }
                    using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                    using (StreamReader sr = new StreamReader(resp.GetResponseStream(), Encoding.UTF8))
                    {
                        sr.ReadToEnd();
                    }
                }
                catch
                {
                    // Non-fatal UI post failure; SSE will show live state
                }
            });
        }

        private void SseLoop()
        {
            while (_running)
            {
                try
                {
                    HttpWebRequest req = (HttpWebRequest)WebRequest.Create(_baseUrl + "/api/stream");
                    req.Method = "GET";
                    req.Timeout = 5000;
                    req.ReadWriteTimeout = 5000;
                    using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                    using (StreamReader sr = new StreamReader(resp.GetResponseStream(), Encoding.UTF8))
                    {
                        Dispatcher.BeginInvoke(new Action(delegate { _statusPill.Text = "LIVE SSE (DirectX GPU)"; _statusPill.Foreground = _goodBrush; }));
                        while (_running)
                        {
                            string line = sr.ReadLine();
                            if (line == null) break;
                            if (!line.StartsWith("data: ")) continue;
                            long nowTicks = DateTime.UtcNow.Ticks;
                            if (nowTicks - _lastRenderTicks < 280000L) continue;
                            _lastRenderTicks = nowTicks;
                            string payload = line.Substring(6);
                            Dictionary<string, object> parsed = _json.Deserialize<Dictionary<string, object>>(payload);
                            if (parsed != null)
                            {
                                Dispatcher.BeginInvoke(new Action<Dictionary<string, object>>(RenderAll), DispatcherPriority.Render, parsed);
                            }
                        }
                    }
                }
                catch
                {
                    if (_running)
                    {
                        Dispatcher.BeginInvoke(new Action(delegate { _statusPill.Text = "reconnecting..."; _statusPill.Foreground = _warnBrush; }));
                        Thread.Sleep(500);
                    }
                }
            }
        }

        private void RenderAll(Dictionary<string, object> st)
        {
            _latestState = st;
            Dictionary<string, object> cfg = GetDict(st, "config");
            Dictionary<string, object> stats = GetDict(st, "stats");
            Dictionary<string, object> last = GetDict(stats, "last");
            Dictionary<string, object> ta = GetDict(st, "tainput");
            Dictionary<string, object> rep = GetDict(st, "replays");

            string mode = GetString(st, "mode", "live");
            string family = GetString(cfg, "family", "speed_exp");
            string maneuver = GetString(st, "maneuver", "speedflip");
            _engineOn = GetBool(st, "engine_enabled", true);

            if (!_syncedOnce)
            {
                _updatingUi = true;
                _modeBox.SelectedItem = mode;
                _curveBox.SelectedItem = family;
                _maneuverBox.SelectedItem = maneuver;
                _maneuverBox.IsEnabled = (mode == "sim");
                UpdateExpSliderRange(family);
                _dzSlider.Value = GetDouble(cfg, "deadzone", 0.05);
                _expSlider.Value = (family == "power" || family == "s_curve")
                    ? GetDouble(cfg, "exponent", 1.35)
                    : GetDouble(cfg, "exp_k", 2.5);
                _spdKSlider.Value = GetDouble(cfg, "speed_coupling", 2.5);
                _tauSlider.Value = GetDouble(st, "tau_ms", 0.0);
                _updatingUi = false;
                _syncedOnce = true;
            }

            _engineBtn.Content = _engineOn ? "Engine: ON" : "Engine: OFF";
            _engineBtn.BorderBrush = _engineOn ? _goodBrush : _badBrush;

            double effHz = GetDouble(stats, "effective_hz", 0.0);
            _hzBadge.Text = _engineOn ? (FormatDouble(effHz, "F0") + " Hz") : "PAUSED";

            // TAInput.ini & Replay Pipeline status
            bool taExists = GetBool(ta, "exists", false);
            if (taExists)
            {
                string taPath = GetString(ta, "path", "");
                string dzTxt = FormatOptDouble(ta, "gamepad_deadzone");
                string ddTxt = FormatOptDouble(ta, "dodge_deadzone");
                string stTxt = FormatOptDouble(ta, "steering_sensitivity");
                string arTxt = FormatOptDouble(ta, "aerial_sensitivity");
                _taInputText.Text = "TAInput.ini: SYNCED | DZ=" + dzTxt + " DodgeDZ=" + ddTxt + " Steer=" + stTxt + " Air=" + arTxt + " | " + taPath;
                _taInputText.Foreground = _goodBrush;
            }
            else
            {
                _taInputText.Text = "TAInput.ini: NOT FOUND (read-only watch active on " + GetString(ta, "path", "Demos/Config") + ")";
                _taInputText.Foreground = _warnBrush;
            }

            int moved = (int)GetDouble(rep, "moved_count", 0.0);
            int parsedCount = (int)GetDouble(rep, "parsed_count", 0.0);
            Dictionary<string, object> latestRep = GetDict(rep, "latest");
            string repSummary = "Replays (" + GetString(rep, "action", "move") + "): moved=" + moved.ToString(CultureInfo.InvariantCulture) + " parsed=" + parsedCount.ToString(CultureInfo.InvariantCulture);
            if (latestRep != null && latestRep.Count > 0)
            {
                repSummary += " | latest: " + GetString(latestRep, "map_name", "?") + " " +
                    ((int)GetDouble(latestRep, "team0_score", 0)).ToString(CultureInfo.InvariantCulture) + "-" +
                    ((int)GetDouble(latestRep, "team1_score", 0)).ToString(CultureInfo.InvariantCulture) +
                    " [" + GetString(latestRep, "player_name", "?") + "]";
            }
            _replayText.Text = repSummary;

            if (last != null)
            {
                double dtMs = GetDouble(last, "dt_ms", 0.0);
                double d1 = GetDouble(last, "d_steer_dt", 0.0);
                _dtHist.Add(dtMs);
                if (_dtHist.Count > 120) _dtHist.RemoveAt(0);
                _d1Hist.Add(d1);
                if (_d1Hist.Count > 120) _d1Hist.RemoveAt(0);

                double speed = GetDouble(last, "speed_uu", 0.0);
                double boostAmt = GetDouble(last, "rl_boost_amount", 100.0);
                double omegaNorm = GetDouble(last, "rl_omega_norm", 0.0);
                double effK = GetDouble(last, "effective_exp_k", 0.0);
                double posZ = GetDouble(last, "rl_pos_z", 0.0);
                bool flipCancel = GetBool(last, "rl_flip_cancel", false);
                bool dodgeActive = GetBool(last, "rl_dodge_active", false);
                bool grounded = GetBool(last, "rl_grounded", true);
                bool inCone = GetBool(last, "speedflip_in_cone", false);
                double coneDeg = GetDouble(last, "speedflip_angle_deg", 0.0);

                _curveBadge.Text = "k_eff=" + FormatDouble(effK, "F2") + " | v=" + FormatDouble(speed, "F0");
                _coneBadge.Text = inCone ? "IN CONE" : (FormatDouble(coneDeg, "F0") + " deg");
                _physBadge.Text = flipCancel ? "FLIP-CANCEL" : (dodgeActive ? "DODGE" : (grounded ? "GROUND" : ("AIR Z=" + FormatDouble(posZ, "F0"))));
                _physBadge.Foreground = flipCancel ? _goodBrush : (dodgeActive ? _warnBrush : _accentBrush);

                if (_hudMode)
                {
                    _hudStripText.Text = "DX | " + GetString(last, "source_name", "-") +
                        " | " + family + " (k=" + FormatDouble(effK, "F2") + ")" +
                        " | v=" + FormatDouble(speed, "F0") + " uu/s" +
                        " | Boost=" + FormatDouble(boostAmt, "F0") + "%" +
                        " | w=" + FormatDouble(omegaNorm, "F2") + "/5.5" +
                        " | Z=" + FormatDouble(posZ, "F0") +
                        " | dt=" + FormatDouble(dtMs, "F2") + "ms" +
                        " | " + _physBadge.Text;
                }
            }

            if (!_hudMode)
            {
                DrawCurveCanvas(st, last);
                DrawPolarCanvas(last);
                DrawDtCanvas();
                DrawPhysicsCanvas(last);
            }
        }

        private void DrawCurveCanvas(Dictionary<string, object> st, Dictionary<string, object> last)
        {
            _curveCanvas.Children.Clear();
            double w = _curveCanvas.ActualWidth;
            double h = _curveCanvas.ActualHeight;
            if (w < 40 || h < 40) return;

            AddLine(_curveCanvas, 0, h * 0.5, w, h * 0.5, _borderBrush, 1.0, false);
            AddLine(_curveCanvas, w * 0.5, 0, w * 0.5, h, _borderBrush, 1.0, false);
            AddLine(_curveCanvas, 0, h, w, 0, FrozenBrush(80, 90, 105, 160), 1.0, true);

            ArrayList pts = st.ContainsKey("curve_points") ? (st["curve_points"] as ArrayList) : null;
            if (pts != null && pts.Count > 1)
            {
                Polyline poly = new Polyline();
                poly.Stroke = _accentBrush;
                poly.StrokeThickness = 2.0;
                for (int i = 0; i < pts.Count; i++)
                {
                    ArrayList pair = pts[i] as ArrayList;
                    if (pair == null || pair.Count < 2) continue;
                    double x = Convert.ToDouble(pair[0], CultureInfo.InvariantCulture);
                    double y = Convert.ToDouble(pair[1], CultureInfo.InvariantCulture);
                    poly.Points.Add(new Point(((x + 1.0) * 0.5) * w, ((1.0 - y) * 0.5) * h));
                }
                _curveCanvas.Children.Add(poly);
            }

            if (last != null)
            {
                double rx = GetDouble(last, "raw_steer", 0.0);
                double ry = GetDouble(last, "smooth_steer", 0.0);
                AddDot(_curveCanvas, ((rx + 1.0) * 0.5) * w, ((1.0 - ry) * 0.5) * h, 5.0, _goodBrush);
            }
        }

        private void DrawPolarCanvas(Dictionary<string, object> last)
        {
            _polarCanvas.Children.Clear();
            double w = _polarCanvas.ActualWidth;
            double h = _polarCanvas.ActualHeight;
            if (w < 40 || h < 40) return;

            double cx = w * 0.5;
            double cy = h * 0.5;
            double r = Math.Min(w, h) * 0.41;

            // 30-42 deg Speedflip wedges
            Brush wedgeBrush = FrozenBrush(34, 197, 94, 50);
            DrawWedge(_polarCanvas, cx, cy, r, -90.0 - 42.0, -90.0 - 30.0, wedgeBrush);
            DrawWedge(_polarCanvas, cx, cy, r, -90.0 + 30.0, -90.0 + 42.0, wedgeBrush);

            double[] rings = new double[] { 0.25, 0.50, 0.75, 1.0 };
            for (int i = 0; i < rings.Length; i++)
            {
                double rr = r * rings[i];
                Ellipse el = new Ellipse { Width = rr * 2, Height = rr * 2, Stroke = _borderBrush, StrokeThickness = 1.0 };
                Canvas.SetLeft(el, cx - rr);
                Canvas.SetTop(el, cy - rr);
                _polarCanvas.Children.Add(el);
            }
            AddLine(_polarCanvas, cx - r, cy, cx + r, cy, _borderBrush, 1.0, false);
            AddLine(_polarCanvas, cx, cy - r, cx, cy + r, _borderBrush, 1.0, false);

            if (last != null)
            {
                double sx = GetDouble(last, "smooth_steer", 0.0);
                double sy = GetDouble(last, "smooth_pitch", 0.0);
                bool inCone = GetBool(last, "speedflip_in_cone", false);
                Brush b = inCone ? _goodBrush : _accentBrush;
                double vx = cx + sx * r;
                double vy = cy - sy * r;
                AddLine(_polarCanvas, cx, cy, vx, vy, b, 2.5, false);
                AddDot(_polarCanvas, vx, vy, 4.5, b);
            }
        }

        private void DrawDtCanvas()
        {
            _dtCanvas.Children.Clear();
            double w = _dtCanvas.ActualWidth;
            double h = _dtCanvas.ActualHeight;
            if (w < 40 || h < 40) return;

            // Fixed reference gridlines (no auto-scale jumping)
            AddLine(_dtCanvas, 0, h * 0.5, w, h * 0.5, _borderBrush, 1.0, true);

            TextBlock legend = new TextBlock
            {
                Text = "Amber: dt ms [FIXED 0..12]   |   Cyan: d(steer)/dt [FIXED -25..+25 1/s]",
                FontFamily = new FontFamily("Consolas"),
                FontSize = 10.5,
                Foreground = _mutedBrush
            };
            Canvas.SetLeft(legend, 6);
            Canvas.SetTop(legend, 4);
            _dtCanvas.Children.Add(legend);

            if (_dtHist.Count >= 2)
            {
                Polyline dtLine = new Polyline { Stroke = _warnBrush, StrokeThickness = 1.8 };
                for (int i = 0; i < _dtHist.Count; i++)
                {
                    double x = (i / (double)(_dtHist.Count - 1)) * w;
                    double norm = Clamp(_dtHist[i] / 12.0, 0.0, 1.0);
                    double y = (h - 6.0) - norm * (h - 26.0);
                    dtLine.Points.Add(new Point(x, y));
                }
                _dtCanvas.Children.Add(dtLine);

                Polyline d1Line = new Polyline { Stroke = _accentBrush, StrokeThickness = 1.6 };
                for (int i = 0; i < _d1Hist.Count; i++)
                {
                    double x = (i / (double)(_d1Hist.Count - 1)) * w;
                    double norm = Clamp(_d1Hist[i] / 25.0, -1.0, 1.0);
                    double y = (h * 0.5 + 8.0) - norm * (h * 0.38);
                    d1Line.Points.Add(new Point(x, y));
                }
                _dtCanvas.Children.Add(d1Line);
            }
        }

        private void DrawPhysicsCanvas(Dictionary<string, object> last)
        {
            _physicsCanvas.Children.Clear();
            double w = _physicsCanvas.ActualWidth;
            double h = _physicsCanvas.ActualHeight;
            if (w < 60 || h < 60 || last == null) return;

            double speed = GetDouble(last, "speed_uu", 0.0);
            double boostAmt = GetDouble(last, "rl_boost_amount", 100.0);
            double wasted = GetDouble(last, "rl_boost_wasted", 0.0);
            double wx = GetDouble(last, "rl_air_wx", 0.0);
            double wy = GetDouble(last, "rl_air_wy", 0.0);
            double wz = GetDouble(last, "rl_air_wz", 0.0);
            double wNorm = GetDouble(last, "rl_omega_norm", 0.0);
            double pitchDeg = GetDouble(last, "rl_pitch_angle_deg", 0.0);
            double posZ = GetDouble(last, "rl_pos_z", 0.0);
            double thrA = GetDouble(last, "rl_throttle_accel", 0.0);
            double dragN = GetDouble(last, "drag_force_n", 0.0);
            double dragW = GetDouble(last, "drag_power_w", 0.0);

            double y = 10.0;
            double rowStep = Math.Max(22.0, (h - 24.0) / 7.5);
            DrawMeter(_physicsCanvas, 10, y, w - 20, "Speed " + FormatDouble(speed, "F0") + "/2300 uu/s", speed / 2300.0, speed >= 2200.0 ? _goodBrush : _accentBrush); y += rowStep;
            DrawMeter(_physicsCanvas, 10, y, w - 20, "Boost Tank " + FormatDouble(boostAmt, "F1") + "% (wasted " + FormatDouble(wasted, "F1") + ")", boostAmt / 100.0, boostAmt > 20.0 ? _warnBrush : _badBrush); y += rowStep;
            DrawMeter(_physicsCanvas, 10, y, w - 20, "Air ||omega|| " + FormatDouble(wNorm, "F2") + "/5.50 rad/s", wNorm / 5.5, _accentBrush); y += rowStep;
            DrawMeter(_physicsCanvas, 10, y, w - 20, "Roll wx=" + FormatDouble(wx, "F2") + " rad/s", Math.Abs(wx) / 5.5, _goodBrush); y += rowStep;
            DrawMeter(_physicsCanvas, 10, y, w - 20, "Pitch wy=" + FormatDouble(wy, "F2") + " (ang " + FormatDouble(pitchDeg, "F1") + " deg)", Math.Abs(wy) / 5.5, _accentBrush); y += rowStep;
            DrawMeter(_physicsCanvas, 10, y, w - 20, "Yaw wz=" + FormatDouble(wz, "F2") + " | Z=" + FormatDouble(posZ, "F0") + " uu", Math.Abs(wz) / 5.5, _accentBrush); y += rowStep;

            TextBlock foot = new TextBlock
            {
                Text = "ThrottleAccel=" + FormatDouble(thrA, "F0") + " uu/s2  |  AeroDrag=" + FormatDouble(dragN, "F1") + " N  |  P_drag=" + FormatDouble(dragW, "F0") + " W  |  Gravity=-650 uu/s2",
                FontFamily = new FontFamily("Consolas"),
                FontSize = 10.5,
                Foreground = _mutedBrush
            };
            Canvas.SetLeft(foot, 10);
            Canvas.SetTop(foot, Math.Min(h - 20, y));
            _physicsCanvas.Children.Add(foot);
        }

        private void DrawMeter(Canvas c, double x, double y, double w, string label, double ratio, Brush fill)
        {
            TextBlock tb = new TextBlock
            {
                Text = label,
                FontFamily = new FontFamily("Consolas"),
                FontSize = 10.5,
                Foreground = _fgBrush
            };
            Canvas.SetLeft(tb, x);
            Canvas.SetTop(tb, y);
            c.Children.Add(tb);

            double barY = y + 14.0;
            double barH = 6.0;
            Rectangle bg = new Rectangle { Width = Math.Max(10, w), Height = barH, Fill = FrozenBrush(31, 41, 55, 255), RadiusX = 3, RadiusY = 3 };
            Canvas.SetLeft(bg, x);
            Canvas.SetTop(bg, barY);
            c.Children.Add(bg);

            double clamped = Clamp(ratio, 0.0, 1.0);
            Rectangle fg = new Rectangle { Width = Math.Max(0, w * clamped), Height = barH, Fill = fill, RadiusX = 3, RadiusY = 3 };
            Canvas.SetLeft(fg, x);
            Canvas.SetTop(fg, barY);
            c.Children.Add(fg);
        }

        private void DrawWedge(Canvas c, double cx, double cy, double r, double startDeg, double endDeg, Brush fill)
        {
            double a1 = startDeg * Math.PI / 180.0;
            double a2 = endDeg * Math.PI / 180.0;
            Point p1 = new Point(cx + r * Math.Cos(a1), cy + r * Math.Sin(a1));
            Point p2 = new Point(cx + r * Math.Cos(a2), cy + r * Math.Sin(a2));
            PathFigure pf = new PathFigure { StartPoint = new Point(cx, cy), IsClosed = true };
            pf.Segments.Add(new LineSegment(p1, true));
            pf.Segments.Add(new ArcSegment(p2, new Size(r, r), 0.0, false, SweepDirection.Clockwise, true));
            PathGeometry pg = new PathGeometry();
            pg.Figures.Add(pf);
            c.Children.Add(new System.Windows.Shapes.Path { Data = pg, Fill = fill });
        }

        private void AddLine(Canvas c, double x1, double y1, double x2, double y2, Brush stroke, double thickness, bool dashed)
        {
            Line ln = new Line { X1 = x1, Y1 = y1, X2 = x2, Y2 = y2, Stroke = stroke, StrokeThickness = thickness };
            if (dashed)
            {
                ln.StrokeDashArray = new DoubleCollection { 4.0, 4.0 };
            }
            c.Children.Add(ln);
        }

        private void AddDot(Canvas c, double cx, double cy, double r, Brush fill)
        {
            Ellipse el = new Ellipse { Width = r * 2, Height = r * 2, Fill = fill };
            Canvas.SetLeft(el, cx - r);
            Canvas.SetTop(el, cy - r);
            c.Children.Add(el);
        }

        private static double Clamp(double v, double lo, double hi)
        {
            if (v < lo) return lo;
            if (v > hi) return hi;
            return v;
        }

        private static string FormatDouble(double v, string fmt)
        {
            return v.ToString(fmt, CultureInfo.InvariantCulture);
        }

        private static Dictionary<string, object> GetDict(Dictionary<string, object> parent, string key)
        {
            if (parent == null || !parent.ContainsKey(key) || parent[key] == null) return null;
            return parent[key] as Dictionary<string, object>;
        }

        private static string GetString(Dictionary<string, object> parent, string key, string fallback)
        {
            if (parent == null || !parent.ContainsKey(key) || parent[key] == null) return fallback;
            return Convert.ToString(parent[key], CultureInfo.InvariantCulture);
        }

        private static bool GetBool(Dictionary<string, object> parent, string key, bool fallback)
        {
            if (parent == null || !parent.ContainsKey(key) || parent[key] == null) return fallback;
            return Convert.ToBoolean(parent[key], CultureInfo.InvariantCulture);
        }

        private static double GetDouble(Dictionary<string, object> parent, string key, double fallback)
        {
            if (parent == null || !parent.ContainsKey(key) || parent[key] == null) return fallback;
            return Convert.ToDouble(parent[key], CultureInfo.InvariantCulture);
        }

        private static string FormatOptDouble(Dictionary<string, object> parent, string key)
        {
            if (parent == null || !parent.ContainsKey(key) || parent[key] == null) return "-";
            return Convert.ToDouble(parent[key], CultureInfo.InvariantCulture).ToString("F2", CultureInfo.InvariantCulture);
        }
    }

    public static class Program
    {
        [STAThread]
        public static void Main(string[] args)
        {
            string url = "http://127.0.0.1:8765";
            bool startHud = false;
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] == "--url" && i + 1 < args.Length)
                {
                    url = args[i + 1];
                    i++;
                }
                else if (args[i] == "--hud")
                {
                    startHud = true;
                }
            }

            RenderOptions.ProcessRenderMode = RenderMode.Default;
            Application app = new Application();
            HudWindow win = new HudWindow(url, startHud);
            app.Run(win);
        }
    }
}
