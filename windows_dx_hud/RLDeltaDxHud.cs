// RL Delta-Curve Lab v2.2.0 - Native Windows DirectX GPU Motorsport Telemetry Cockpit
// Frameless glass WPF Direct3D hardware rendering (ZERO DLL injection, ZERO game hooks, ZERO Admin).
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
using System.Windows.Input;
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
        private readonly Dictionary<string, Border> _modePills;
        private readonly Dictionary<string, Border> _curvePills;
        private readonly Dictionary<string, Border> _simPills;

        private volatile bool _running;
        private Thread _sseThread;
        private bool _syncedOnce;
        private bool _updatingUi;
        private bool _engineOn;
        private bool _hudMode;
        private bool _clickThrough;
        private bool _consoleVisible;
        private bool _recording;
        private int _lastDiagSeq;
        private long _lastRenderTicks;
        private string _activeMode;
        private string _activeFamily;
        private string _activeManeuver;
        private double _savedWidth;
        private double _savedHeight;

        private Brush _obsidianBrush;
        private Brush _panelBrush;
        private Brush _panelAltBrush;
        private Brush _scopeBgBrush;
        private Brush _borderBrush;
        private Brush _gridBrush;
        private Brush _fgBrush;
        private Brush _mutedBrush;
        private Brush _cyanBrush;
        private Brush _cyanGlowBg;
        private Brush _amberBrush;
        private Brush _emeraldBrush;
        private Brush _violetBrush;
        private Brush _redBrush;
        private Brush _pillBgBrush;
        private Brush _pillActiveBg;
        private FontFamily _monoFont;
        private FontFamily _uiFont;

        private Border _outerShell;
        private Grid _mainLayout;
        private Border _titleBar;
        private Grid _bodyGrid;
        private Border _compactStrip;

        private Ellipse _liveDot;
        private TextBlock _topKpiText;
        private TextBlock _statusText;
        private Border _consoleToggleBtn;
        private TextBlock _consoleToggleText;
        private Border _compactBtn;
        private TextBlock _compactBtnText;
        private Border _topmostBtn;
        private TextBlock _topmostBtnText;
        private Border _clickBtn;
        private TextBlock _clickBtnText;
        private Slider _opacitySlider;

        private Border _simGroup;
        private TextBlock _formulaText;
        private Slider _dzSlider;
        private Slider _expSlider;
        private Slider _spdKSlider;
        private Slider _tauSlider;
        private TextBlock _dzVal;
        private TextBlock _expLabel;
        private TextBlock _expVal;
        private TextBlock _spdKLabel;
        private TextBlock _spdKVal;
        private TextBlock _tauVal;

        private Border _enginePill;
        private TextBlock _enginePillText;
        private Border _recTile;
        private TextBlock _recTileText;
        private TextBlock _taBadge;
        private TextBlock _taDetail;
        private TextBlock _repBadge;
        private TextBlock _repDetail;

        private TextBlock _curveBadge;
        private TextBlock _gaugeBadge;
        private TextBlock _scopeBadge;
        private TextBlock _footStripText;

        private Border _consoleCard;
        private TextBlock _consoleBadge;
        private ScrollViewer _consoleScroll;
        private StackPanel _consoleLines;
        private TextBox _consoleInput;

        private Canvas _curveCanvas;
        private Canvas _gaugeCanvas;
        private Canvas _polarCanvas;
        private Canvas _attitudeCanvas;
        private Canvas _scopeCanvas;

        private TextBlock _hudLineMain;
        private TextBlock _hudStateBadge;
        private Border _hudBoostFill;
        private Dictionary<string, object> _latestState;

        public HudWindow(string baseUrl, bool startHud)
        {
            _baseUrl = baseUrl.TrimEnd('/');
            _startHud = startHud;
            _json = new JavaScriptSerializer();
            _json.MaxJsonLength = 4 * 1024 * 1024;
            _dtHist = new List<double>();
            _d1Hist = new List<double>();
            _modePills = new Dictionary<string, Border>();
            _curvePills = new Dictionary<string, Border>();
            _simPills = new Dictionary<string, Border>();
            _engineOn = true;
            _hudMode = false;
            _clickThrough = false;
            _consoleVisible = true;
            _recording = false;
            _lastDiagSeq = 0;
            _syncedOnce = false;
            _updatingUi = false;
            _lastRenderTicks = 0;
            _activeMode = "live";
            _activeFamily = "speed_exp";
            _activeManeuver = "speedflip";
            _savedWidth = 1240;
            _savedHeight = 860;

            _obsidianBrush = FrozenBrush(7, 10, 16, 248);
            _panelBrush = FrozenBrush(14, 20, 32, 242);
            _panelAltBrush = FrozenBrush(17, 24, 39, 242);
            _scopeBgBrush = FrozenBrush(8, 12, 20, 255);
            _borderBrush = FrozenBrush(30, 41, 59, 255);
            _gridBrush = FrozenBrush(24, 34, 52, 255);
            _fgBrush = FrozenBrush(234, 242, 252, 255);
            _mutedBrush = FrozenBrush(134, 150, 174, 255);
            _cyanBrush = FrozenBrush(0, 229, 255, 255);
            _cyanGlowBg = FrozenBrush(0, 229, 255, 28);
            _amberBrush = FrozenBrush(255, 176, 32, 255);
            _emeraldBrush = FrozenBrush(16, 185, 129, 255);
            _violetBrush = FrozenBrush(168, 85, 247, 255);
            _redBrush = FrozenBrush(239, 68, 68, 255);
            _pillBgBrush = FrozenBrush(17, 24, 39, 255);
            _pillActiveBg = FrozenBrush(8, 51, 68, 255);
            _monoFont = new FontFamily("Consolas");
            _uiFont = new FontFamily("Segoe UI");

            Title = "RL Delta-Curve Lab v2.2.0 - DirectX Telemetry Cockpit";
            Width = 1240;
            Height = 860;
            MinWidth = 760;
            MinHeight = 68;
            WindowStyle = WindowStyle.None;
            AllowsTransparency = true;
            Background = Brushes.Transparent;
            Foreground = _fgBrush;
            ResizeMode = ResizeMode.CanResizeWithGrip;
            WindowStartupLocation = WindowStartupLocation.CenterScreen;

            BuildUi();

            Loaded += OnWindowLoaded;
            Closing += OnWindowClosing;
            SizeChanged += delegate(object s, SizeChangedEventArgs e)
            {
                if (_latestState != null && !_hudMode)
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
            _outerShell = new Border
            {
                Background = _obsidianBrush,
                BorderBrush = _borderBrush,
                BorderThickness = new Thickness(1.2),
                CornerRadius = new CornerRadius(12),
                Padding = new Thickness(0),
                ClipToBounds = true
            };
            Content = _outerShell;

            _mainLayout = new Grid();
            _mainLayout.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            _mainLayout.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
            _mainLayout.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            _outerShell.Child = _mainLayout;

            BuildTitleBar();
            BuildCockpitBody();
            BuildCompactStrip();
        }

        private void BuildTitleBar()
        {
            _titleBar = new Border
            {
                Background = FrozenBrush(10, 14, 23, 255),
                BorderBrush = _borderBrush,
                BorderThickness = new Thickness(0, 0, 0, 1),
                Padding = new Thickness(12, 7, 10, 7)
            };
            _titleBar.MouseLeftButtonDown += delegate(object s, MouseButtonEventArgs e)
            {
                if (e.LeftButton == MouseButtonState.Pressed)
                {
                    try { DragMove(); } catch { }
                }
            };

            DockPanel dock = new DockPanel();

            // Right window actions + HUD controls
            StackPanel right = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
            DockPanel.SetDock(right, Dock.Right);

            right.Children.Add(new TextBlock
            {
                Text = "OPACITY",
                FontFamily = _monoFont,
                FontSize = 9.5,
                Foreground = _mutedBrush,
                VerticalAlignment = VerticalAlignment.Center,
                Margin = new Thickness(0, 0, 5, 0)
            });
            _opacitySlider = new Slider
            {
                Minimum = 0.35,
                Maximum = 1.0,
                SmallChange = 0.05,
                Value = 0.97,
                Width = 62,
                VerticalAlignment = VerticalAlignment.Center,
                Margin = new Thickness(0, 0, 10, 0)
            };
            _opacitySlider.ValueChanged += delegate(object s, RoutedPropertyChangedEventArgs<double> e)
            {
                if (_outerShell != null) _outerShell.Opacity = _opacitySlider.Value;
            };
            right.Children.Add(_opacitySlider);

            _consoleToggleBtn = MakePill("CONSOLE: ON", true, 84, delegate
            {
                _consoleVisible = !_consoleVisible;
                if (_consoleCard != null) _consoleCard.Visibility = _consoleVisible ? Visibility.Visible : Visibility.Collapsed;
                SetPillState(_consoleToggleBtn, _consoleToggleText, _consoleVisible, _consoleVisible ? "CONSOLE: ON" : "CONSOLE: OFF");
            }, out _consoleToggleText);
            _consoleToggleBtn.Margin = new Thickness(0, 0, 5, 0);
            _compactBtn = MakePill("COMPACT HUD", false, 88, delegate { SetHudMode(!_hudMode); }, out _compactBtnText);
            _compactBtn.Margin = new Thickness(0, 0, 5, 0);
            _topmostBtn = MakePill("TOP: OFF", false, 68, delegate
            {
                Topmost = !Topmost;
                SetPillState(_topmostBtn, _topmostBtnText, Topmost, Topmost ? "TOP: ON" : "TOP: OFF");
            }, out _topmostBtnText);
            _topmostBtn.Margin = new Thickness(0, 0, 5, 0);
            _clickBtn = MakePill("CLICK: OFF", false, 78, OnToggleClickThrough, out _clickBtnText);
            _clickBtn.Margin = new Thickness(0, 0, 10, 0);
            right.Children.Add(_consoleToggleBtn);
            right.Children.Add(_compactBtn);
            right.Children.Add(_topmostBtn);
            right.Children.Add(_clickBtn);

            right.Children.Add(MakeWinBtn("_", _mutedBrush, delegate { WindowState = WindowState.Minimized; }));
            right.Children.Add(MakeWinBtn("[]", _mutedBrush, delegate
            {
                if (_hudMode) return;
                WindowState = (WindowState == WindowState.Maximized) ? WindowState.Normal : WindowState.Maximized;
            }));
            right.Children.Add(MakeWinBtn("X", _redBrush, delegate { Close(); }));
            dock.Children.Add(right);

            // Left title & DirectX tier pill
            StackPanel left = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
            _liveDot = new Ellipse { Width = 8, Height = 8, Fill = _amberBrush, Margin = new Thickness(0, 0, 8, 0), VerticalAlignment = VerticalAlignment.Center };
            left.Children.Add(_liveDot);
            left.Children.Add(new TextBlock
            {
                Text = "RL DELTA LAB",
                FontFamily = _uiFont,
                FontSize = 13.5,
                FontWeight = FontWeights.Bold,
                Foreground = _fgBrush,
                VerticalAlignment = VerticalAlignment.Center,
                Margin = new Thickness(0, 0, 6, 0)
            });
            left.Children.Add(new TextBlock
            {
                Text = "// v2.2.0",
                FontFamily = _monoFont,
                FontSize = 11.5,
                Foreground = _cyanBrush,
                VerticalAlignment = VerticalAlignment.Center,
                Margin = new Thickness(0, 0, 10, 0)
            });

            int tier = RenderCapability.Tier >> 16;
            Border tierBadge = new Border
            {
                Background = _cyanGlowBg,
                BorderBrush = _cyanBrush,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(4),
                Padding = new Thickness(6, 1, 6, 1),
                Margin = new Thickness(0, 0, 10, 0),
                Child = new TextBlock
                {
                    Text = "DIRECTX GPU TIER " + tier.ToString(CultureInfo.InvariantCulture),
                    FontFamily = _monoFont,
                    FontSize = 9.5,
                    FontWeight = FontWeights.Bold,
                    Foreground = _cyanBrush
                }
            };
            left.Children.Add(tierBadge);

            _topKpiText = new TextBlock
            {
                Text = "0 Hz  |  dt -- ms  |  jit -- us",
                FontFamily = _monoFont,
                FontSize = 10.5,
                Foreground = _mutedBrush,
                VerticalAlignment = VerticalAlignment.Center,
                Margin = new Thickness(0, 0, 10, 0)
            };
            left.Children.Add(_topKpiText);

            _statusText = new TextBlock
            {
                Text = "CONNECTING",
                FontFamily = _monoFont,
                FontSize = 9.5,
                Foreground = _amberBrush,
                VerticalAlignment = VerticalAlignment.Center
            };
            left.Children.Add(_statusText);

            dock.Children.Add(left);
            _titleBar.Child = dock;
            Grid.SetRow(_titleBar, 0);
            _mainLayout.Children.Add(_titleBar);
        }

        private void BuildCockpitBody()
        {
            _bodyGrid = new Grid { Margin = new Thickness(10) };
            _bodyGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(268, GridUnitType.Pixel) });
            _bodyGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            Grid.SetRow(_bodyGrid, 1);
            _mainLayout.Children.Add(_bodyGrid);

            // LEFT TACTICAL SIDEBAR
            Border sidebar = new Border
            {
                Background = _panelBrush,
                BorderBrush = _borderBrush,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(10),
                Padding = new Thickness(10),
                Margin = new Thickness(0, 0, 10, 0)
            };
            StackPanel side = new StackPanel();
            sidebar.Child = side;
            Grid.SetColumn(sidebar, 0);
            _bodyGrid.Children.Add(sidebar);

            side.Children.Add(MakeSectionHeader("INPUT SOURCE"));
            WrapPanel modeWrap = new WrapPanel { Margin = new Thickness(0, 0, 0, 6) };
            string[] modes = new string[] { "live", "xinput", "kbm", "sim" };
            for (int i = 0; i < modes.Length; i++)
            {
                string m = modes[i];
                TextBlock lbl;
                Border pill = MakePill(m.ToUpperInvariant(), m == _activeMode, 56, delegate
                {
                    if (_updatingUi) return;
                    _activeMode = m;
                    RefreshPillGroups();
                    PostJson("/api/config", "{\"mode\":\"" + m + "\"}");
                }, out lbl);
                pill.Margin = new Thickness(0, 0, 4, 4);
                _modePills[m] = pill;
                modeWrap.Children.Add(pill);
            }
            side.Children.Add(modeWrap);

            // Sim Scenarios (visible ONLY when mode == sim)
            StackPanel simStack = new StackPanel();
            simStack.Children.Add(MakeSectionHeader("SIM SCENARIO"));
            WrapPanel simWrap = new WrapPanel();
            string[] sims = new string[] { "speedflip", "supersonic_drift", "micro_dribble", "half_flip", "full_sweep" };
            string[] simShort = new string[] { "SPEEDFLIP", "SUPERSONIC", "DRIBBLE", "HALF-FLIP", "SWEEP" };
            for (int i = 0; i < sims.Length; i++)
            {
                string mv = sims[i];
                TextBlock lbl;
                Border pill = MakePill(simShort[i], mv == _activeManeuver, 76, delegate
                {
                    if (_updatingUi) return;
                    _activeManeuver = mv;
                    RefreshPillGroups();
                    PostJson("/api/config", "{\"maneuver\":\"" + mv + "\"}");
                }, out lbl);
                pill.Margin = new Thickness(0, 0, 4, 4);
                _simPills[mv] = pill;
                simWrap.Children.Add(pill);
            }
            simStack.Children.Add(simWrap);
            _simGroup = new Border
            {
                Child = simStack,
                Margin = new Thickness(0, 0, 0, 6),
                Visibility = Visibility.Collapsed
            };
            side.Children.Add(_simGroup);

            // Equation Pill Grid
            side.Children.Add(MakeSectionHeader("RESPONSE EQUATION"));
            WrapPanel eqWrap = new WrapPanel { Margin = new Thickness(0, 0, 0, 4) };
            string[] fams = new string[] { "speed_exp", "exponential", "power", "s_curve", "dual_zone", "cubic_bezier", "newton_poly" };
            for (int i = 0; i < fams.Length; i++)
            {
                string f = fams[i];
                TextBlock lbl;
                Border pill = MakePill(f, f == _activeFamily, 118, delegate
                {
                    if (_updatingUi) return;
                    _activeFamily = f;
                    UpdateExpSliderRange(f);
                    RefreshPillGroups();
                    PostJson("/api/config", "{\"family\":\"" + f + "\"}");
                }, out lbl);
                pill.Margin = new Thickness(0, 0, 5, 4);
                _curvePills[f] = pill;
                eqWrap.Children.Add(pill);
            }
            side.Children.Add(eqWrap);

            _formulaText = new TextBlock
            {
                Text = "f(a,v) = expm1(k_eff(v)*a) / expm1(k_eff(v))",
                FontFamily = _monoFont,
                FontSize = 9.5,
                Foreground = _cyanBrush,
                Margin = new Thickness(2, 0, 0, 10)
            };
            side.Children.Add(_formulaText);

            // Sliders
            side.Children.Add(MakeSectionHeader("TUNING PARAMETERS"));
            _dzSlider = MakeSlider(0.0, 0.40, 0.01, 0.05);
            _dzVal = MakeMonoVal("0.05");
            _dzSlider.ValueChanged += delegate(object s, RoutedPropertyChangedEventArgs<double> e)
            {
                _dzVal.Text = FormatDouble(_dzSlider.Value, "F2");
                if (!_updatingUi) PostJson("/api/config", "{\"deadzone\":" + FormatDouble(_dzSlider.Value, "F3") + "}");
            };
            side.Children.Add(MakeSliderRow("DEADZONE", _dzSlider, _dzVal, _fgBrush));

            _expSlider = MakeSlider(-6.0, 6.0, 0.1, 2.5);
            _expVal = MakeMonoVal("2.50");
            _expLabel = new TextBlock { Text = "k CURVATURE", FontFamily = _monoFont, FontSize = 9.5, Foreground = _mutedBrush };
            _expSlider.ValueChanged += delegate(object s, RoutedPropertyChangedEventArgs<double> e)
            {
                _expVal.Text = FormatDouble(_expSlider.Value, "F2");
                if (_updatingUi) return;
                string field = (_activeFamily == "power" || _activeFamily == "s_curve") ? "exponent" : "exp_k";
                PostJson("/api/config", "{\"" + field + "\":" + FormatDouble(_expSlider.Value, "F3") + "}");
            };
            side.Children.Add(MakeCustomSliderRow(_expLabel, _expSlider, _expVal));

            _spdKSlider = MakeSlider(-4.0, 6.0, 0.1, 2.5);
            _spdKVal = MakeMonoVal("2.50");
            _spdKLabel = new TextBlock { Text = "SPEED k(v)", FontFamily = _monoFont, FontSize = 9.5, Foreground = _violetBrush };
            _spdKSlider.ValueChanged += delegate(object s, RoutedPropertyChangedEventArgs<double> e)
            {
                _spdKVal.Text = FormatDouble(_spdKSlider.Value, "F2");
                if (!_updatingUi) PostJson("/api/config", "{\"speed_coupling\":" + FormatDouble(_spdKSlider.Value, "F3") + "}");
            };
            side.Children.Add(MakeCustomSliderRow(_spdKLabel, _spdKSlider, _spdKVal));

            _tauSlider = MakeSlider(0.0, 60.0, 1.0, 0.0);
            _tauVal = MakeMonoVal("0 ms");
            _tauSlider.ValueChanged += delegate(object s, RoutedPropertyChangedEventArgs<double> e)
            {
                _tauVal.Text = FormatDouble(_tauSlider.Value, "F0") + " ms";
                if (!_updatingUi) PostJson("/api/config", "{\"tau_ms\":" + FormatDouble(_tauSlider.Value, "F1") + "}");
            };
            side.Children.Add(MakeSliderRow("SMOOTH TAU", _tauSlider, _tauVal, _fgBrush));

            // Action buttons
            side.Children.Add(MakeSectionHeader("ENGINE & I/O"));
            _enginePill = MakeActionTile("ENGINE: ACTIVE", _emeraldBrush, delegate
            {
                bool next = !_engineOn;
                PostJson("/api/engine", "{\"enabled\":" + (next ? "true" : "false") + "}");
            }, out _enginePillText);
            _enginePill.Margin = new Thickness(0, 0, 0, 5);
            side.Children.Add(_enginePill);

            Grid ioGrid = new Grid { Margin = new Thickness(0, 0, 0, 6) };
            ioGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            ioGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            ioGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            ioGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            ioGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });

            TextBlock t1, t2, t3, tLua;
            Border bExp = MakeActionTile("EXPORT LUT+INI", _cyanBrush, delegate { PostJson("/api/export-lut", "{}"); }, out t1);
            bExp.Margin = new Thickness(0, 0, 3, 4);
            Grid.SetRow(bExp, 0); Grid.SetColumn(bExp, 0); ioGrid.Children.Add(bExp);

            Border bScan = MakeActionTile("SCAN REPLAYS", _amberBrush, delegate { PostJson("/api/replays/scan", "{}"); }, out t2);
            bScan.Margin = new Thickness(3, 0, 0, 4);
            Grid.SetRow(bScan, 0); Grid.SetColumn(bScan, 1); ioGrid.Children.Add(bScan);

            Border bRefill = MakeActionTile("REFILL BOOST TANK", _emeraldBrush, delegate { PostJson("/api/config", "{\"refill_boost\":true}"); }, out t3);
            bRefill.Margin = new Thickness(0, 0, 0, 4);
            Grid.SetRow(bRefill, 1); Grid.SetColumn(bRefill, 0);
            bRefill.SetValue(Grid.ColumnSpanProperty, 2);
            ioGrid.Children.Add(bRefill);

            _recTile = MakeActionTile("REC ACTIONS", _redBrush, delegate
            {
                bool nextRec = !_recording;
                PostJson("/api/record", "{\"recording\":" + (nextRec ? "true" : "false") + "}");
                AppendConsoleLine("SYS", nextRec ? "Requested action session recording START" : "Requested action session recording STOP", _violetBrush);
            }, out _recTileText);
            _recTile.Margin = new Thickness(0, 0, 3, 0);
            Grid.SetRow(_recTile, 2); Grid.SetColumn(_recTile, 0); ioGrid.Children.Add(_recTile);

            Border bLuaJit = MakeActionTile("LUAJIT CONSOLE", _violetBrush, delegate
            {
                _consoleVisible = true;
                if (_consoleCard != null) _consoleCard.Visibility = Visibility.Visible;
                SetPillState(_consoleToggleBtn, _consoleToggleText, true, "CONSOLE: ON");
                TriggerLuaJitConsole();
            }, out tLua);
            bLuaJit.Margin = new Thickness(3, 0, 0, 0);
            Grid.SetRow(bLuaJit, 2); Grid.SetColumn(bLuaJit, 1); ioGrid.Children.Add(bLuaJit);
            side.Children.Add(ioGrid);

            // Status Cards: TAInput.ini & Replay Pipeline
            side.Children.Add(MakeSectionHeader("LIVE SYNC STATUS"));
            Border taCard = new Border
            {
                Background = _panelAltBrush,
                BorderBrush = _borderBrush,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(6),
                Padding = new Thickness(8, 6, 8, 6),
                Margin = new Thickness(0, 0, 0, 5)
            };
            StackPanel taStack = new StackPanel();
            _taBadge = new TextBlock { Text = "TAInput.ini // WAIT", FontFamily = _monoFont, FontSize = 10, FontWeight = FontWeights.Bold, Foreground = _amberBrush };
            _taDetail = new TextBlock { Text = "Read-only watcher active", FontFamily = _monoFont, FontSize = 9.5, Foreground = _mutedBrush, Margin = new Thickness(0, 2, 0, 0) };
            taStack.Children.Add(_taBadge);
            taStack.Children.Add(_taDetail);
            taCard.Child = taStack;
            side.Children.Add(taCard);

            Border repCard = new Border
            {
                Background = _panelAltBrush,
                BorderBrush = _borderBrush,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(6),
                Padding = new Thickness(8, 6, 8, 6)
            };
            StackPanel repStack = new StackPanel();
            _repBadge = new TextBlock { Text = "REPLAYS // move (0/0)", FontFamily = _monoFont, FontSize = 10, FontWeight = FontWeights.Bold, Foreground = _cyanBrush };
            _repDetail = new TextBlock { Text = "No new .replay files moved", FontFamily = _monoFont, FontSize = 9.5, Foreground = _mutedBrush, Margin = new Thickness(0, 2, 0, 0) };
            repStack.Children.Add(_repBadge);
            repStack.Children.Add(_repDetail);
            repCard.Child = repStack;
            side.Children.Add(repCard);

            // RIGHT MAIN TELEMETRY STAGE
            Grid stage = new Grid();
            stage.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1.25, GridUnitType.Star) });
            stage.RowDefinitions.Add(new RowDefinition { Height = new GridLength(0.75, GridUnitType.Star) });
            stage.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            stage.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            Grid.SetColumn(stage, 1);
            _bodyGrid.Children.Add(stage);

            // Top hero row (Curve + Instrument Cluster)
            Grid hero = new Grid { Margin = new Thickness(0, 0, 0, 8) };
            hero.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1.0, GridUnitType.Star) });
            hero.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1.12, GridUnitType.Star) });
            Grid.SetRow(hero, 0);
            stage.Children.Add(hero);

            _curveCanvas = new Canvas { Background = _scopeBgBrush, ClipToBounds = true };
            _curveBadge = MakeBadge("k_eff=0.00 | v=0", _cyanBrush);
            Border curveCard = MakeInstrumentCard("RESPONSE CURVE & SPEED ENVELOPE", _curveBadge, _curveCanvas);
            curveCard.Margin = new Thickness(0, 0, 5, 0);
            Grid.SetColumn(curveCard, 0);
            hero.Children.Add(curveCard);

            // Right Hero Instrument Cluster (Radial Gauge + Polar Cone + Air Attitude)
            Grid clusterInner = new Grid();
            clusterInner.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1.15, GridUnitType.Star) });
            clusterInner.RowDefinitions.Add(new RowDefinition { Height = new GridLength(0.85, GridUnitType.Star) });
            clusterInner.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1.05, GridUnitType.Star) });
            clusterInner.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(0.95, GridUnitType.Star) });

            _gaugeCanvas = new Canvas { Background = _scopeBgBrush, ClipToBounds = true };
            _polarCanvas = new Canvas { Background = _scopeBgBrush, ClipToBounds = true };
            _attitudeCanvas = new Canvas { Background = _scopeBgBrush, ClipToBounds = true };

            Border gWrap = WrapScope(_gaugeCanvas, new Thickness(0, 0, 4, 4));
            Grid.SetRow(gWrap, 0); Grid.SetColumn(gWrap, 0); clusterInner.Children.Add(gWrap);
            Border pWrap = WrapScope(_polarCanvas, new Thickness(4, 0, 0, 4));
            Grid.SetRow(pWrap, 0); Grid.SetColumn(pWrap, 1); clusterInner.Children.Add(pWrap);
            Border aWrap = WrapScope(_attitudeCanvas, new Thickness(0, 4, 0, 0));
            Grid.SetRow(aWrap, 1); Grid.SetColumn(aWrap, 0);
            aWrap.SetValue(Grid.ColumnSpanProperty, 2);
            clusterInner.Children.Add(aWrap);

            _gaugeBadge = MakeBadge("GROUND", _emeraldBrush);
            Border clusterCard = MakeInstrumentCard("SPEED / BOOST TACHOMETER + RADAR + AIR OMEGA", _gaugeBadge, clusterInner);
            clusterCard.Margin = new Thickness(5, 0, 0, 0);
            Grid.SetColumn(clusterCard, 1);
            hero.Children.Add(clusterCard);

            // Bottom Fixed-Scale Oscilloscope
            _scopeCanvas = new Canvas { Background = _scopeBgBrush, ClipToBounds = true };
            _scopeBadge = MakeBadge("FIXED 0..12ms  |  -25..+25 1/s", _amberBrush);
            Border scopeCard = MakeInstrumentCard("DUAL-CHANNEL DELTA-TIME OSCILLOSCOPE", _scopeBadge, _scopeCanvas);
            Grid.SetRow(scopeCard, 1);
            stage.Children.Add(scopeCard);

            // Collapsible Telemetry & Mistake Diagnostic Console (safe localhost /api/* only)
            _consoleCard = new Border
            {
                Background = _panelBrush,
                BorderBrush = _borderBrush,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(10),
                Padding = new Thickness(9, 7, 9, 7),
                Margin = new Thickness(0, 8, 0, 0),
                Visibility = Visibility.Visible
            };
            Grid cGrid = new Grid();
            cGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            cGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            cGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });

            DockPanel cHead = new DockPanel { Margin = new Thickness(0, 0, 0, 5) };
            StackPanel cRight = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
            DockPanel.SetDock(cRight, Dock.Right);
            _consoleBadge = MakeBadge("MISTAKES 0 | CONE 0/0 | REC OFF", _emeraldBrush);
            _consoleBadge.VerticalAlignment = VerticalAlignment.Center;
            _consoleBadge.Margin = new Thickness(0, 0, 8, 0);
            cRight.Children.Add(_consoleBadge);
            TextBlock mkLbl, clrLbl;
            Border mkBtn = MakePill("MISTAKES", false, 64, delegate { RunConsoleCommand("mistakes"); }, out mkLbl);
            mkBtn.Margin = new Thickness(0, 0, 4, 0);
            Border clrBtn = MakePill("CLEAR", false, 50, delegate { RunConsoleCommand("clear"); }, out clrLbl);
            cRight.Children.Add(mkBtn);
            cRight.Children.Add(clrBtn);
            cHead.Children.Add(cRight);
            cHead.Children.Add(new TextBlock
            {
                Text = "TELEMETRY & MISTAKE CONSOLE",
                FontFamily = _monoFont,
                FontSize = 10,
                FontWeight = FontWeights.Bold,
                Foreground = _mutedBrush,
                VerticalAlignment = VerticalAlignment.Center
            });
            Grid.SetRow(cHead, 0);
            cGrid.Children.Add(cHead);

            _consoleLines = new StackPanel();
            _consoleScroll = new ScrollViewer
            {
                Height = 92,
                VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
                HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
                Content = _consoleLines
            };
            Border cLogWrap = new Border
            {
                Background = _scopeBgBrush,
                BorderBrush = _borderBrush,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(6),
                Padding = new Thickness(7, 4, 7, 4),
                Child = _consoleScroll
            };
            Grid.SetRow(cLogWrap, 1);
            cGrid.Children.Add(cLogWrap);

            Border promptWrap = new Border
            {
                Background = _scopeBgBrush,
                BorderBrush = _borderBrush,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(6),
                Padding = new Thickness(7, 3, 7, 3),
                Margin = new Thickness(0, 5, 0, 0)
            };
            DockPanel pDock = new DockPanel();
            TextBlock pArrow = new TextBlock
            {
                Text = "> ",
                FontFamily = _monoFont,
                FontSize = 11,
                FontWeight = FontWeights.Bold,
                Foreground = _cyanBrush,
                VerticalAlignment = VerticalAlignment.Center
            };
            DockPanel.SetDock(pArrow, Dock.Left);
            pDock.Children.Add(pArrow);
            _consoleInput = new TextBox
            {
                Text = "",
                FontFamily = _monoFont,
                FontSize = 11,
                Background = Brushes.Transparent,
                Foreground = _fgBrush,
                CaretBrush = _cyanBrush,
                BorderThickness = new Thickness(0),
                Padding = new Thickness(0)
            };
            _consoleInput.KeyDown += delegate(object s, KeyEventArgs e)
            {
                if (e.Key == Key.Enter || e.Key == Key.Return)
                {
                    e.Handled = true;
                    string cmd = _consoleInput.Text;
                    _consoleInput.Text = "";
                    RunConsoleCommand(cmd);
                }
            };
            pDock.Children.Add(_consoleInput);
            promptWrap.Child = pDock;
            Grid.SetRow(promptWrap, 2);
            cGrid.Children.Add(promptWrap);

            _consoleCard.Child = cGrid;
            Grid.SetRow(_consoleCard, 2);
            stage.Children.Add(_consoleCard);

            // Footer telemetry strip
            Border foot = new Border
            {
                Background = _panelBrush,
                BorderBrush = _borderBrush,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(7),
                Padding = new Thickness(10, 5, 10, 5),
                Margin = new Thickness(0, 8, 0, 0)
            };
            _footStripText = new TextBlock
            {
                Text = "Accel 0 uu/s2  |  AeroDrag 0.0 N  |  P_drag 0 W  |  Gravity -650 uu/s2  |  Map Unknown  |  LUT -",
                FontFamily = _monoFont,
                FontSize = 10.5,
                Foreground = _mutedBrush
            };
            foot.Child = _footStripText;
            Grid.SetRow(foot, 3);
            stage.Children.Add(foot);
        }

        private void BuildCompactStrip()
        {
            _compactStrip = new Border
            {
                Background = FrozenBrush(7, 10, 16, 220),
                BorderBrush = _cyanBrush,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(8),
                Padding = new Thickness(12, 8, 12, 8),
                Margin = new Thickness(6),
                Visibility = Visibility.Collapsed
            };
            DockPanel dock = new DockPanel();

            TextBlock expTxt;
            Border expBtn = MakePill("EXPAND", true, 70, delegate { SetHudMode(false); }, out expTxt);
            DockPanel.SetDock(expBtn, Dock.Right);
            dock.Children.Add(expBtn);

            _hudStateBadge = new TextBlock
            {
                Text = "GROUND",
                FontFamily = _monoFont,
                FontSize = 11,
                FontWeight = FontWeights.Bold,
                Foreground = _emeraldBrush,
                VerticalAlignment = VerticalAlignment.Center,
                Margin = new Thickness(0, 0, 12, 0)
            };
            DockPanel.SetDock(_hudStateBadge, Dock.Right);
            dock.Children.Add(_hudStateBadge);

            StackPanel left = new StackPanel { Orientation = Orientation.Vertical, VerticalAlignment = VerticalAlignment.Center };
            _hudLineMain = new TextBlock
            {
                Text = "DX // connecting...",
                FontFamily = _monoFont,
                FontSize = 12,
                Foreground = _fgBrush
            };
            Border boostTrack = new Border
            {
                Width = 340,
                Height = 5,
                Background = FrozenBrush(24, 34, 52, 255),
                CornerRadius = new CornerRadius(3),
                HorizontalAlignment = HorizontalAlignment.Left,
                Margin = new Thickness(0, 5, 0, 0)
            };
            _hudBoostFill = new Border
            {
                Width = 340,
                Height = 5,
                Background = _amberBrush,
                CornerRadius = new CornerRadius(3),
                HorizontalAlignment = HorizontalAlignment.Left
            };
            boostTrack.Child = _hudBoostFill;
            left.Children.Add(_hudLineMain);
            left.Children.Add(boostTrack);
            dock.Children.Add(left);

            _compactStrip.Child = dock;
            Grid.SetRow(_compactStrip, 2);
            _mainLayout.Children.Add(_compactStrip);
        }

        private Border WrapScope(UIElement child, Thickness margin)
        {
            return new Border
            {
                Background = _scopeBgBrush,
                BorderBrush = _borderBrush,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(6),
                Margin = margin,
                Child = child
            };
        }

        private Border MakeInstrumentCard(string title, TextBlock badge, UIElement content)
        {
            Border card = new Border
            {
                Background = _panelBrush,
                BorderBrush = _borderBrush,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(10),
                Padding = new Thickness(9)
            };
            Grid g = new Grid();
            g.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            g.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });

            DockPanel head = new DockPanel { Margin = new Thickness(0, 0, 0, 7) };
            TextBlock tb = new TextBlock
            {
                Text = title,
                FontFamily = _monoFont,
                FontSize = 10,
                FontWeight = FontWeights.Bold,
                Foreground = _mutedBrush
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
                CornerRadius = new CornerRadius(6),
                Child = content
            };
            Grid.SetRow(wrap, 1);
            g.Children.Add(wrap);
            card.Child = g;
            return card;
        }

        private TextBlock MakeSectionHeader(string text)
        {
            return new TextBlock
            {
                Text = text,
                FontFamily = _monoFont,
                FontSize = 9.5,
                FontWeight = FontWeights.Bold,
                Foreground = _mutedBrush,
                Margin = new Thickness(1, 4, 0, 5)
            };
        }

        private TextBlock MakeBadge(string text, Brush color)
        {
            return new TextBlock
            {
                Text = text,
                FontFamily = _monoFont,
                FontSize = 10,
                FontWeight = FontWeights.Bold,
                Foreground = color
            };
        }

        private TextBlock MakeMonoVal(string text)
        {
            return new TextBlock
            {
                Text = text,
                FontFamily = _monoFont,
                FontSize = 10.5,
                Foreground = _fgBrush,
                HorizontalAlignment = HorizontalAlignment.Right
            };
        }

        private Slider MakeSlider(double min, double max, double step, double val)
        {
            return new Slider
            {
                Minimum = min,
                Maximum = max,
                SmallChange = step,
                LargeChange = step * 5.0,
                Value = val,
                Margin = new Thickness(0, 1, 0, 4)
            };
        }

        private StackPanel MakeSliderRow(string label, Slider sl, TextBlock valText, Brush labelColor)
        {
            TextBlock lb = new TextBlock { Text = label, FontFamily = _monoFont, FontSize = 9.5, Foreground = labelColor };
            return MakeCustomSliderRow(lb, sl, valText);
        }

        private StackPanel MakeCustomSliderRow(TextBlock lb, Slider sl, TextBlock valText)
        {
            StackPanel sp = new StackPanel { Margin = new Thickness(0, 0, 0, 3) };
            DockPanel row = new DockPanel();
            DockPanel.SetDock(valText, Dock.Right);
            row.Children.Add(valText);
            row.Children.Add(lb);
            sp.Children.Add(row);
            sp.Children.Add(sl);
            return sp;
        }

        private Border MakePill(string text, bool active, double minW, Action onClick, out TextBlock labelOut)
        {
            TextBlock tb = new TextBlock
            {
                Text = text,
                FontFamily = _monoFont,
                FontSize = 9.5,
                FontWeight = FontWeights.Bold,
                Foreground = active ? _cyanBrush : _mutedBrush,
                HorizontalAlignment = HorizontalAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center
            };
            Border b = new Border
            {
                MinWidth = minW,
                Padding = new Thickness(6, 4, 6, 4),
                CornerRadius = new CornerRadius(5),
                Background = active ? _pillActiveBg : _pillBgBrush,
                BorderBrush = active ? _cyanBrush : _borderBrush,
                BorderThickness = new Thickness(1),
                Cursor = Cursors.Hand,
                Child = tb
            };
            b.MouseLeftButtonUp += delegate(object s, MouseButtonEventArgs e)
            {
                e.Handled = true;
                onClick();
            };
            labelOut = tb;
            return b;
        }

        private Border MakeActionTile(string text, Brush accent, Action onClick, out TextBlock labelOut)
        {
            TextBlock tb = new TextBlock
            {
                Text = text,
                FontFamily = _monoFont,
                FontSize = 9.5,
                FontWeight = FontWeights.Bold,
                Foreground = accent,
                HorizontalAlignment = HorizontalAlignment.Center
            };
            Border b = new Border
            {
                Background = _pillBgBrush,
                BorderBrush = accent,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(6),
                Padding = new Thickness(6, 6, 6, 6),
                Cursor = Cursors.Hand,
                Child = tb
            };
            b.MouseLeftButtonUp += delegate(object s, MouseButtonEventArgs e)
            {
                e.Handled = true;
                onClick();
            };
            labelOut = tb;
            return b;
        }

        private Border MakeWinBtn(string glyph, Brush fg, Action onClick)
        {
            Border b = new Border
            {
                Width = 26,
                Height = 22,
                CornerRadius = new CornerRadius(4),
                Background = _pillBgBrush,
                BorderBrush = _borderBrush,
                BorderThickness = new Thickness(1),
                Margin = new Thickness(3, 0, 0, 0),
                Cursor = Cursors.Hand,
                Child = new TextBlock
                {
                    Text = glyph,
                    FontFamily = _monoFont,
                    FontSize = 10,
                    FontWeight = FontWeights.Bold,
                    Foreground = fg,
                    HorizontalAlignment = HorizontalAlignment.Center,
                    VerticalAlignment = VerticalAlignment.Center
                }
            };
            b.MouseLeftButtonUp += delegate(object s, MouseButtonEventArgs e)
            {
                e.Handled = true;
                onClick();
            };
            return b;
        }

        private void SetPillState(Border b, TextBlock tb, bool active, string text)
        {
            if (text != null) tb.Text = text;
            b.Background = active ? _pillActiveBg : _pillBgBrush;
            b.BorderBrush = active ? _cyanBrush : _borderBrush;
            tb.Foreground = active ? _cyanBrush : _mutedBrush;
        }

        private void RefreshPillGroups()
        {
            foreach (KeyValuePair<string, Border> kv in _modePills)
            {
                SetPillState(kv.Value, (TextBlock)kv.Value.Child, kv.Key == _activeMode, null);
            }
            foreach (KeyValuePair<string, Border> kv in _curvePills)
            {
                SetPillState(kv.Value, (TextBlock)kv.Value.Child, kv.Key == _activeFamily, null);
            }
            foreach (KeyValuePair<string, Border> kv in _simPills)
            {
                SetPillState(kv.Value, (TextBlock)kv.Value.Child, kv.Key == _activeManeuver, null);
            }
            _simGroup.Visibility = (_activeMode == "sim") ? Visibility.Visible : Visibility.Collapsed;
            UpdateFormulaLabel(_activeFamily);
        }

        private void UpdateFormulaLabel(string family)
        {
            if (family == "speed_exp") _formulaText.Text = "f(a,v) = expm1(k_eff(v)*a) / expm1(k_eff(v))";
            else if (family == "exponential") _formulaText.Text = "f(a)   = (exp(k*a) - 1) / (exp(k) - 1)";
            else if (family == "power") _formulaText.Text = "f(a)   = sign(a) * |a| ^ Exp";
            else if (family == "s_curve") _formulaText.Text = "f(a)   = lerp(a^p, smoothstep(a^p), b)";
            else if (family == "dual_zone") _formulaText.Text = "f(a)   = piecewise power @ knee (kx, ky)";
            else if (family == "newton_poly") _formulaText.Text = "N(a)   = sum f[x0..xj] prod(a - xi)";
            else _formulaText.Text = "B(t)   = 28-step bisection cubic Bezier";
        }

        private void UpdateExpSliderRange(string family)
        {
            bool prev = _updatingUi;
            _updatingUi = true;
            if (family == "power" || family == "s_curve")
            {
                _expLabel.Text = "EXPONENT (p)";
                _expSlider.Minimum = 0.25;
                _expSlider.Maximum = 3.0;
                _expSlider.SmallChange = 0.05;
            }
            else
            {
                _expLabel.Text = "CURVATURE (k)";
                _expSlider.Minimum = -6.0;
                _expSlider.Maximum = 6.0;
                _expSlider.SmallChange = 0.1;
            }
            _spdKSlider.IsEnabled = (family == "speed_exp");
            _spdKLabel.Foreground = (family == "speed_exp") ? _violetBrush : _mutedBrush;
            _updatingUi = prev;
        }

        private void OnWindowLoaded(object sender, RoutedEventArgs e)
        {
            Activate();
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

        private void SetHudMode(bool enabled)
        {
            if (enabled == _hudMode) return;
            _hudMode = enabled;
            if (_hudMode)
            {
                _savedWidth = Width;
                _savedHeight = Height;
                _titleBar.Visibility = Visibility.Collapsed;
                _bodyGrid.Visibility = Visibility.Collapsed;
                _compactStrip.Visibility = Visibility.Visible;
                _outerShell.CornerRadius = new CornerRadius(10);
                Topmost = true;
                SetPillState(_topmostBtn, _topmostBtnText, true, "TOP: ON");
                SetPillState(_compactBtn, _compactBtnText, true, "FULL LAB");
                WindowState = WindowState.Normal;
                Width = 780;
                Height = 76;
            }
            else
            {
                _compactStrip.Visibility = Visibility.Collapsed;
                _titleBar.Visibility = Visibility.Visible;
                _bodyGrid.Visibility = Visibility.Visible;
                _outerShell.CornerRadius = new CornerRadius(12);
                SetPillState(_compactBtn, _compactBtnText, false, "COMPACT HUD");
                Width = Math.Max(900, _savedWidth);
                Height = Math.Max(600, _savedHeight);
            }
        }

        private void OnToggleClickThrough()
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
            SetPillState(_clickBtn, _clickBtnText, _clickThrough, _clickThrough ? "CLICK: ON" : "CLICK: OFF");
        }

        private void PostJson(string path, string body)
        {
            PostJsonWithCallback(path, body, null);
        }

        private void PostJsonWithCallback(string path, string body, Action<string> onResponse)
        {
            ThreadPool.QueueUserWorkItem(delegate(object state)
            {
                string respText = null;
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
                        respText = sr.ReadToEnd();
                    }
                }
                catch { }
                if (onResponse != null && respText != null)
                {
                    Dispatcher.BeginInvoke(new Action<string>(onResponse), DispatcherPriority.Normal, respText);
                }
            });
        }

        private void TriggerLuaJitConsole()
        {
            AppendConsoleLine("SYS", "Requesting standalone LuaJIT console via localhost API...", _violetBrush);
            PostJsonWithCallback("/api/luajit-console", "{}", delegate(string respText)
            {
                try
                {
                    Dictionary<string, object> res = _json.Deserialize<Dictionary<string, object>>(respText);
                    bool ok = GetBool(res, "launched", false);
                    string cmd = GetString(res, "command", "luajit lua/rl_console_monitor.lua --live");
                    if (ok)
                    {
                        AppendConsoleLine("GOOD", "Launched " + cmd, _emeraldBrush);
                    }
                    else
                    {
                        string reason = GetString(res, "reason", "LuaJIT unavailable");
                        AppendConsoleLine("WARN", reason + " | Run: " + cmd, _amberBrush);
                    }
                }
                catch
                {
                    AppendConsoleLine("WARN", "Failed to parse LuaJIT response.", _amberBrush);
                }
            });
        }

        private Brush LevelBrush(string level)
        {
            if (level == "MISTAKE") return _redBrush;
            if (level == "WARN") return _amberBrush;
            if (level == "GOOD") return _emeraldBrush;
            if (level == "ACTION") return _cyanBrush;
            return _violetBrush;
        }

        private void AppendConsoleLine(string level, string text, Brush color)
        {
            if (_consoleLines == null) return;
            string ts = DateTime.Now.ToString("HH:mm:ss", CultureInfo.InvariantCulture);
            TextBlock tb = new TextBlock
            {
                Text = "[" + ts + "] " + level + "  " + text,
                FontFamily = _monoFont,
                FontSize = 10,
                Foreground = color,
                TextWrapping = TextWrapping.Wrap,
                Margin = new Thickness(0, 1, 0, 1)
            };
            _consoleLines.Children.Add(tb);
            while (_consoleLines.Children.Count > 80)
            {
                _consoleLines.Children.RemoveAt(0);
            }
            if (_consoleScroll != null) _consoleScroll.ScrollToEnd();
        }

        private void RunConsoleCommand(string raw)
        {
            if (raw == null) return;
            string line = raw.Trim();
            if (line.Length == 0) return;
            AppendConsoleLine("CMD", "> " + line, _violetBrush);
            string[] parts = line.Split(new char[] { ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries);
            string cmd = parts[0].ToLowerInvariant();
            string arg = (parts.Length > 1) ? parts[1].ToLowerInvariant() : "";
            double numVal;

            if (cmd == "help")
            {
                AppendConsoleLine("SYS", "help | mistakes | rec start|stop | luajit | mode live|xinput|kbm|sim | curve <name> | dz <v> | k <v> | kv <v> | tau <ms> | engine on|off | export | scan | refill | status | clear", _mutedBrush);
            }
            else if (cmd == "clear")
            {
                PostJson("/api/diagnostics/clear", "{}");
                if (_consoleLines != null) _consoleLines.Children.Clear();
                _lastDiagSeq = 0;
                AppendConsoleLine("SYS", "Console cleared.", _violetBrush);
            }
            else if (cmd == "mistakes")
            {
                Dictionary<string, object> diag = GetDict(_latestState, "diagnostics");
                int tot = (int)GetDouble(diag, "total_mistakes", 0.0);
                int hits = (int)GetDouble(diag, "cone_hits", 0.0);
                int miss = (int)GetDouble(diag, "cone_misses", 0.0);
                Dictionary<string, object> counts = GetDict(diag, "mistake_counts");
                StringBuilder sb = new StringBuilder();
                if (counts != null)
                {
                    foreach (KeyValuePair<string, object> kv in counts)
                    {
                        if (sb.Length > 0) sb.Append(", ");
                        sb.Append(kv.Key + ":" + Convert.ToString(kv.Value, CultureInfo.InvariantCulture));
                    }
                }
                string detail = (sb.Length > 0) ? sb.ToString() : "none";
                AppendConsoleLine(tot > 0 ? "MISTAKE" : "GOOD", "Mistakes=" + tot.ToString(CultureInfo.InvariantCulture) + " | Cone=" + hits.ToString(CultureInfo.InvariantCulture) + "/" + miss.ToString(CultureInfo.InvariantCulture) + " | " + detail, tot > 0 ? _redBrush : _emeraldBrush);
            }
            else if (cmd == "rec" && (arg == "start" || arg == "on"))
            {
                PostJson("/api/record", "{\"recording\":true}");
            }
            else if (cmd == "rec" && (arg == "stop" || arg == "off"))
            {
                PostJson("/api/record", "{\"recording\":false}");
            }
            else if (cmd == "luajit")
            {
                TriggerLuaJitConsole();
            }
            else if (cmd == "mode" && arg.Length > 0)
            {
                PostJson("/api/config", "{\"mode\":\"" + arg + "\"}");
            }
            else if (cmd == "curve" && arg.Length > 0)
            {
                PostJson("/api/config", "{\"family\":\"" + arg + "\"}");
            }
            else if (cmd == "dz" && double.TryParse(arg, NumberStyles.Float, CultureInfo.InvariantCulture, out numVal))
            {
                PostJson("/api/config", "{\"deadzone\":" + FormatDouble(numVal, "F3") + "}");
            }
            else if (cmd == "k" && double.TryParse(arg, NumberStyles.Float, CultureInfo.InvariantCulture, out numVal))
            {
                PostJson("/api/config", "{\"exp_k\":" + FormatDouble(numVal, "F3") + "}");
            }
            else if (cmd == "kv" && double.TryParse(arg, NumberStyles.Float, CultureInfo.InvariantCulture, out numVal))
            {
                PostJson("/api/config", "{\"speed_coupling\":" + FormatDouble(numVal, "F3") + "}");
            }
            else if (cmd == "tau" && double.TryParse(arg, NumberStyles.Float, CultureInfo.InvariantCulture, out numVal))
            {
                PostJson("/api/config", "{\"tau_ms\":" + FormatDouble(numVal, "F1") + "}");
            }
            else if (cmd == "engine" && (arg == "on" || arg == "off"))
            {
                PostJson("/api/engine", "{\"enabled\":" + (arg == "on" ? "true" : "false") + "}");
            }
            else if (cmd == "export")
            {
                PostJsonWithCallback("/api/export-lut", "{}", delegate(string resp)
                {
                    try
                    {
                        Dictionary<string, object> res = _json.Deserialize<Dictionary<string, object>>(resp);
                        AppendConsoleLine("GOOD", "Exported LUT " + GetString(res, "checksum_short", "-") + " (.json .hpp .rs .lua + TAInput_sync_snippet.ini)", _emeraldBrush);
                    }
                    catch { }
                });
            }
            else if (cmd == "scan")
            {
                PostJsonWithCallback("/api/replays/scan", "{}", delegate(string resp)
                {
                    try
                    {
                        Dictionary<string, object> res = _json.Deserialize<Dictionary<string, object>>(resp);
                        Dictionary<string, object> rep = GetDict(res, "replays");
                        AppendConsoleLine("SYS", "Replays parsed=" + ((int)GetDouble(rep, "parsed_count", 0.0)).ToString(CultureInfo.InvariantCulture), _cyanBrush);
                    }
                    catch { }
                });
            }
            else if (cmd == "refill")
            {
                PostJson("/api/config", "{\"refill_boost\":true}");
                AppendConsoleLine("GOOD", "Boost tank refilled.", _emeraldBrush);
            }
            else if (cmd == "status")
            {
                Dictionary<string, object> cfg = GetDict(_latestState, "config");
                Dictionary<string, object> stats = GetDict(_latestState, "stats");
                AppendConsoleLine("SYS", "v" + GetString(_latestState, "version", "?") + " | mode=" + GetString(_latestState, "mode", "?") + " | curve=" + GetString(cfg, "family", "?") + " | hz=" + FormatDouble(GetDouble(stats, "effective_hz", 0.0), "F0") + " | rec=" + (_recording ? "ON" : "OFF"), _cyanBrush);
            }
            else
            {
                AppendConsoleLine("WARN", "Unknown command '" + cmd + "'. Type 'help'.", _amberBrush);
            }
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
                        Dispatcher.BeginInvoke(new Action(delegate
                        {
                            _liveDot.Fill = _emeraldBrush;
                            _statusText.Text = "LIVE SSE";
                            _statusText.Foreground = _emeraldBrush;
                        }));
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
                        Dispatcher.BeginInvoke(new Action(delegate
                        {
                            _liveDot.Fill = _amberBrush;
                            _statusText.Text = "RECONNECT";
                            _statusText.Foreground = _amberBrush;
                        }));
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
            Dictionary<string, object> diag = GetDict(st, "diagnostics");
            Dictionary<string, object> rec = GetDict(st, "recorder");
            Dictionary<string, object> lut = GetDict(st, "lut");
            Dictionary<string, object> lw = GetDict(st, "log_watcher");

            string mode = GetString(st, "mode", "live");
            string family = GetString(cfg, "family", "speed_exp");
            string maneuver = GetString(st, "maneuver", "speedflip");
            double cfgDz = GetDouble(cfg, "deadzone", 0.05);
            double cfgExpK = GetDouble(cfg, "exp_k", 2.5);
            double cfgSpdK = GetDouble(cfg, "speed_coupling", 2.5);
            _engineOn = GetBool(st, "engine_enabled", true);

            if (!_syncedOnce)
            {
                _updatingUi = true;
                _activeMode = mode;
                _activeFamily = family;
                _activeManeuver = maneuver;
                UpdateExpSliderRange(family);
                RefreshPillGroups();
                _dzSlider.Value = cfgDz;
                _expSlider.Value = (family == "power" || family == "s_curve")
                    ? GetDouble(cfg, "exponent", 1.35)
                    : cfgExpK;
                _spdKSlider.Value = cfgSpdK;
                _tauSlider.Value = GetDouble(st, "tau_ms", 0.0);
                _updatingUi = false;
                _syncedOnce = true;
            }

            _enginePillText.Text = _engineOn ? "ENGINE: ACTIVE" : "ENGINE: PAUSED";
            _enginePillText.Foreground = _engineOn ? _emeraldBrush : _redBrush;
            _enginePill.BorderBrush = _engineOn ? _emeraldBrush : _redBrush;
            _liveDot.Fill = _engineOn ? _emeraldBrush : _amberBrush;

            // TAInput & Replay cards
            if (GetBool(ta, "exists", false))
            {
                _taBadge.Text = "TAInput.ini // SYNCED";
                _taBadge.Foreground = _emeraldBrush;
                _taDetail.Text = "DZ=" + FormatOptDouble(ta, "gamepad_deadzone") +
                    "  DDZ=" + FormatOptDouble(ta, "dodge_deadzone") +
                    "  Steer=" + FormatOptDouble(ta, "steering_sensitivity") +
                    "  Air=" + FormatOptDouble(ta, "aerial_sensitivity");
            }
            else
            {
                _taBadge.Text = "TAInput.ini // NOT FOUND";
                _taBadge.Foreground = _amberBrush;
                _taDetail.Text = "Watching Config\\TAInput.ini (read-only)";
            }

            int moved = (int)GetDouble(rep, "moved_count", 0.0);
            int parsedCount = (int)GetDouble(rep, "parsed_count", 0.0);
            _repBadge.Text = "REPLAYS // " + GetString(rep, "action", "move") + " (" + moved.ToString(CultureInfo.InvariantCulture) + "/" + parsedCount.ToString(CultureInfo.InvariantCulture) + ")";
            Dictionary<string, object> latRep = GetDict(rep, "latest");
            if (latRep != null && latRep.Count > 0)
            {
                _repDetail.Text = GetString(latRep, "map_name", "?") + " " +
                    ((int)GetDouble(latRep, "team0_score", 0)).ToString(CultureInfo.InvariantCulture) + "-" +
                    ((int)GetDouble(latRep, "team1_score", 0)).ToString(CultureInfo.InvariantCulture) +
                    " [" + GetString(latRep, "player_name", "?") + "]";
            }
            else
            {
                _repDetail.Text = "Ready: Demos -> replays\\archive";
            }

            // Sync Recorder tile & Diagnostic Console
            _recording = GetBool(rec, "recording", false);
            int recTicks = (int)GetDouble(rec, "ticks_recorded", 0.0);
            if (_recTile != null && _recTileText != null)
            {
                _recTileText.Text = _recording ? "STOP REC (" + recTicks.ToString(CultureInfo.InvariantCulture) + ")" : "REC ACTIONS";
                _recTileText.Foreground = _recording ? _amberBrush : _redBrush;
                _recTile.BorderBrush = _recording ? _amberBrush : _redBrush;
            }

            if (diag != null && _consoleBadge != null)
            {
                int totalMistakes = (int)GetDouble(diag, "total_mistakes", 0.0);
                int cHits = (int)GetDouble(diag, "cone_hits", 0.0);
                int cMiss = (int)GetDouble(diag, "cone_misses", 0.0);
                _consoleBadge.Text = "MISTAKES " + totalMistakes.ToString(CultureInfo.InvariantCulture) +
                    " | CONE " + cHits.ToString(CultureInfo.InvariantCulture) + "/" + cMiss.ToString(CultureInfo.InvariantCulture) +
                    " | REC " + (_recording ? "ON" : "OFF");
                _consoleBadge.Foreground = (totalMistakes > 0) ? _redBrush : _emeraldBrush;

                IList evList = diag.ContainsKey("events") ? (diag["events"] as IList) : null;
                if (evList != null)
                {
                    for (int i = 0; i < evList.Count; i++)
                    {
                        Dictionary<string, object> ev = evList[i] as Dictionary<string, object>;
                        if (ev == null) continue;
                        int seq = (int)GetDouble(ev, "seq", 0.0);
                        if (seq > _lastDiagSeq)
                        {
                            _lastDiagSeq = seq;
                            string lv = GetString(ev, "level", "SYS");
                            string code = GetString(ev, "code", "");
                            string msg = GetString(ev, "message", "");
                            string fix = GetString(ev, "fix", "");
                            string lineText = code + ": " + msg + ((fix.Length > 0) ? " -> FIX: " + fix : "");
                            AppendConsoleLine(lv, lineText, LevelBrush(lv));
                        }
                    }
                }
            }

            double effHz = GetDouble(stats, "effective_hz", 0.0);
            double jitUs = GetDouble(stats, "jitter_us", 0.0);
            double dtMs = 0.0;
            if (last != null)
            {
                dtMs = GetDouble(last, "dt_ms", 0.0);
                double d1 = GetDouble(last, "d_steer_dt", 0.0);
                _dtHist.Add(dtMs);
                if (_dtHist.Count > 140) _dtHist.RemoveAt(0);
                _d1Hist.Add(d1);
                if (_d1Hist.Count > 140) _d1Hist.RemoveAt(0);

                _topKpiText.Text = (_engineOn ? FormatDouble(effHz, "F0") + " Hz" : "PAUSED") +
                    "  |  dt " + FormatDouble(dtMs, "F2") + " ms" +
                    "  |  jit " + FormatDouble(jitUs, "F0") + " us";

                double speed = GetDouble(last, "speed_uu", 0.0);
                double boostAmt = GetDouble(last, "rl_boost_amount", 100.0);
                double omegaNorm = GetDouble(last, "rl_omega_norm", 0.0);
                double effK = GetDouble(last, "effective_exp_k", 0.0);
                double posZ = GetDouble(last, "rl_pos_z", 0.0);
                bool flipCancel = GetBool(last, "rl_flip_cancel", false);
                bool dodgeActive = GetBool(last, "rl_dodge_active", false);
                bool grounded = GetBool(last, "rl_grounded", true);
                string stateTag = flipCancel ? "FLIP-CANCEL" : (dodgeActive ? "DODGE" : (grounded ? "GROUND" : "AIR Z=" + FormatDouble(posZ, "F0")));
                Brush stateCol = flipCancel ? _emeraldBrush : (dodgeActive ? _amberBrush : (grounded ? _emeraldBrush : _cyanBrush));

                _curveBadge.Text = "k_eff=" + FormatDouble(effK, "F2") + "  |  v=" + FormatDouble(speed, "F0") + " uu/s";
                _gaugeBadge.Text = stateTag;
                _gaugeBadge.Foreground = stateCol;

                double thrA = GetDouble(last, "rl_throttle_accel", 0.0);
                double dragN = GetDouble(last, "drag_force_n", 0.0);
                double dragW = GetDouble(last, "drag_power_w", 0.0);
                _footStripText.Text = "SRC " + GetString(last, "source_name", "-") +
                    "  |  Accel " + FormatDouble(thrA, "F0") + " uu/s2" +
                    "  |  Drag " + FormatDouble(dragN, "F1") + " N (" + FormatDouble(dragW, "F0") + " W)" +
                    "  |  g=-650 uu/s2" +
                    "  |  Map " + GetString(lw, "map_name", "Unknown") +
                    "  |  LUT " + GetString(lut, "checksum_short", "-");

                if (_hudMode)
                {
                    _hudLineMain.Text = "DX  " + GetString(last, "source_name", "-") +
                        "  |  " + family + " (k=" + FormatDouble(effK, "F2") + ")" +
                        "  |  " + FormatDouble(speed, "F0") + " uu/s" +
                        "  |  BOOST " + FormatDouble(boostAmt, "F0") + "%" +
                        "  |  w=" + FormatDouble(omegaNorm, "F2") + "/5.5" +
                        "  |  " + FormatDouble(dtMs, "F2") + "ms";
                    _hudStateBadge.Text = stateTag;
                    _hudStateBadge.Foreground = stateCol;
                    _hudBoostFill.Width = Math.Max(0.0, 340.0 * Clamp(boostAmt / 100.0, 0.0, 1.0));
                    _hudBoostFill.Background = (boostAmt > 20.0) ? _amberBrush : _redBrush;
                }
            }

            if (!_hudMode)
            {
                DrawCurveCanvas(st, last, family, cfgDz, cfgExpK, cfgSpdK);
                DrawGaugeCanvas(last);
                DrawPolarCanvas(last);
                DrawAttitudeCanvas(last);
                DrawScopeCanvas();
            }
        }

        private static double EvalExp(double a, double k)
        {
            double ac = Clamp(a, 0.0, 1.0);
            if (ac <= 0.0) return 0.0;
            if (ac >= 1.0) return 1.0;
            double kf = Clamp(k, -8.0, 8.0);
            if (Math.Abs(kf) < 1e-6) return Clamp(ac * (1.0 + 0.5 * kf * (ac - 1.0)), 0.0, 1.0);
            return Clamp((Math.Exp(kf * ac) - 1.0) / (Math.Exp(kf) - 1.0), 0.0, 1.0);
        }

        private void DrawGhostSpeedCurve(double dz, double kVal, Brush stroke)
        {
            double w = _curveCanvas.ActualWidth;
            double h = _curveCanvas.ActualHeight;
            Polyline poly = new Polyline { Stroke = stroke, StrokeThickness = 1.25, StrokeDashArray = new DoubleCollection { 4.0, 3.0 } };
            int steps = 60;
            for (int i = 0; i <= steps; i++)
            {
                double x = -1.0 + (2.0 * i) / steps;
                double ax = Math.Abs(x);
                double y = 0.0;
                if (ax > dz)
                {
                    double norm = (ax - dz) / (1.0 - dz);
                    double mag = EvalExp(norm, kVal);
                    y = (x < 0.0) ? -mag : mag;
                }
                poly.Points.Add(new Point(((x + 1.0) * 0.5) * w, ((1.0 - y) * 0.5) * h));
            }
            _curveCanvas.Children.Add(poly);
        }

        private void DrawCurveCanvas(Dictionary<string, object> st, Dictionary<string, object> last, string family, double dz, double expK, double spdK)
        {
            _curveCanvas.Children.Clear();
            double w = _curveCanvas.ActualWidth;
            double h = _curveCanvas.ActualHeight;
            if (w < 40 || h < 40) return;

            for (int i = 1; i < 4; i++)
            {
                AddLine(_curveCanvas, (w * i) / 4.0, 0, (w * i) / 4.0, h, _gridBrush, 1.0, false);
                AddLine(_curveCanvas, 0, (h * i) / 4.0, w, (h * i) / 4.0, _gridBrush, 1.0, false);
            }
            AddLine(_curveCanvas, 0, h * 0.5, w, h * 0.5, _borderBrush, 1.2, false);
            AddLine(_curveCanvas, w * 0.5, 0, w * 0.5, h, _borderBrush, 1.2, false);
            AddLine(_curveCanvas, 0, h, w, 0, FrozenBrush(71, 85, 105, 160), 1.0, true);

            if (family == "speed_exp")
            {
                DrawGhostSpeedCurve(dz, expK, _violetBrush);
                DrawGhostSpeedCurve(dz, expK + spdK, _amberBrush);
                TextBlock gl = new TextBlock
                {
                    Text = "Violet: v=0  |  Cyan: live v  |  Amber: v=2300",
                    FontFamily = _monoFont,
                    FontSize = 9.5,
                    Foreground = _mutedBrush
                };
                Canvas.SetLeft(gl, 8);
                Canvas.SetTop(gl, 6);
                _curveCanvas.Children.Add(gl);
            }

            IList pts = (st != null && st.ContainsKey("curve_points")) ? (st["curve_points"] as IList) : null;
            if (pts != null && pts.Count > 1)
            {
                Polygon area = new Polygon { Fill = FrozenBrush(0, 229, 255, 22) };
                Polyline line = new Polyline { Stroke = _cyanBrush, StrokeThickness = 2.4 };
                area.Points.Add(new Point(0, h * 0.5));
                for (int i = 0; i < pts.Count; i++)
                {
                    IList pair = pts[i] as IList;
                    if (pair == null || pair.Count < 2) continue;
                    double x = Convert.ToDouble(pair[0], CultureInfo.InvariantCulture);
                    double y = Convert.ToDouble(pair[1], CultureInfo.InvariantCulture);
                    Point pt = new Point(((x + 1.0) * 0.5) * w, ((1.0 - y) * 0.5) * h);
                    line.Points.Add(pt);
                    area.Points.Add(pt);
                }
                area.Points.Add(new Point(w, h * 0.5));
                _curveCanvas.Children.Add(area);
                _curveCanvas.Children.Add(line);
            }

            if (last != null)
            {
                double rx = GetDouble(last, "raw_steer", 0.0);
                double ry = GetDouble(last, "smooth_steer", 0.0);
                double px = ((rx + 1.0) * 0.5) * w;
                double py = ((1.0 - ry) * 0.5) * h;
                AddLine(_curveCanvas, px, 0, px, h, FrozenBrush(16, 185, 129, 80), 1.0, true);
                AddLine(_curveCanvas, 0, py, w, py, FrozenBrush(16, 185, 129, 80), 1.0, true);
                AddDot(_curveCanvas, px, py, 8.0, FrozenBrush(16, 185, 129, 70));
                AddDot(_curveCanvas, px, py, 4.5, _emeraldBrush);
            }
        }

        private void DrawGaugeCanvas(Dictionary<string, object> last)
        {
            _gaugeCanvas.Children.Clear();
            double w = _gaugeCanvas.ActualWidth;
            double h = _gaugeCanvas.ActualHeight;
            if (w < 60 || h < 60) return;

            double speed = (last != null) ? GetDouble(last, "speed_uu", 0.0) : 0.0;
            double boost = (last != null) ? GetDouble(last, "rl_boost_amount", 100.0) : 100.0;
            double wasted = (last != null) ? GetDouble(last, "rl_boost_wasted", 0.0) : 0.0;

            double cx = w * 0.5;
            double cy = h * 0.54;
            double rOuter = Math.Min(w, h) * 0.42;
            double rInner = rOuter * 0.78;
            double startDeg = 150.0;
            double sweepDeg = 240.0;

            // Tracks
            DrawArc(_gaugeCanvas, cx, cy, rOuter, startDeg, startDeg + sweepDeg, _gridBrush, 9.0);
            DrawArc(_gaugeCanvas, cx, cy, rOuter, startDeg + sweepDeg * (2200.0 / 2300.0), startDeg + sweepDeg, FrozenBrush(16, 185, 129, 100), 9.0);
            DrawArc(_gaugeCanvas, cx, cy, rInner, startDeg, startDeg + sweepDeg, _gridBrush, 6.0);

            // Active arcs
            double spRatio = Clamp(speed / 2300.0, 0.0, 1.0);
            if (spRatio > 0.005)
            {
                DrawArc(_gaugeCanvas, cx, cy, rOuter, startDeg, startDeg + sweepDeg * spRatio, speed >= 2200.0 ? _emeraldBrush : _cyanBrush, 9.0);
            }
            double bRatio = Clamp(boost / 100.0, 0.0, 1.0);
            if (bRatio > 0.005)
            {
                DrawArc(_gaugeCanvas, cx, cy, rInner, startDeg, startDeg + sweepDeg * bRatio, boost > 20.0 ? _amberBrush : _redBrush, 6.0);
            }

            AddCenteredText(_gaugeCanvas, FormatDouble(speed, "F0"), cx, cy - 18, 22, _fgBrush, true);
            AddCenteredText(_gaugeCanvas, "UU/S", cx, cy + 7, 9, _mutedBrush, false);
            AddCenteredText(_gaugeCanvas, "BOOST " + FormatDouble(boost, "F0") + "%", cx, cy + rInner * 0.58, 10, _amberBrush, true);
            AddCenteredText(_gaugeCanvas, "WASTE " + FormatDouble(wasted, "F1"), cx, cy + rInner * 0.80, 8.5, _mutedBrush, false);
        }

        private void DrawPolarCanvas(Dictionary<string, object> last)
        {
            _polarCanvas.Children.Clear();
            double w = _polarCanvas.ActualWidth;
            double h = _polarCanvas.ActualHeight;
            if (w < 60 || h < 60) return;

            double cx = w * 0.5;
            double cy = h * 0.52;
            double r = Math.Min(w, h) * 0.40;

            Brush wedge = FrozenBrush(16, 185, 129, 55);
            DrawWedge(_polarCanvas, cx, cy, r, -90.0 - 42.0, -90.0 - 30.0, wedge);
            DrawWedge(_polarCanvas, cx, cy, r, -90.0 + 30.0, -90.0 + 42.0, wedge);

            double[] rings = new double[] { 0.33, 0.66, 1.0 };
            for (int i = 0; i < rings.Length; i++)
            {
                double rr = r * rings[i];
                Ellipse el = new Ellipse { Width = rr * 2, Height = rr * 2, Stroke = _gridBrush, StrokeThickness = 1.0 };
                Canvas.SetLeft(el, cx - rr);
                Canvas.SetTop(el, cy - rr);
                _polarCanvas.Children.Add(el);
            }
            AddLine(_polarCanvas, cx - r, cy, cx + r, cy, _borderBrush, 1.0, false);
            AddLine(_polarCanvas, cx, cy - r, cx, cy + r, _borderBrush, 1.0, false);

            string coneLabel = "30-42 DEG CONE";
            Brush coneCol = _mutedBrush;
            if (last != null)
            {
                double sx = GetDouble(last, "smooth_steer", 0.0);
                double sy = GetDouble(last, "smooth_pitch", 0.0);
                bool inCone = GetBool(last, "speedflip_in_cone", false);
                double deg = GetDouble(last, "speedflip_angle_deg", 0.0);
                coneCol = inCone ? _emeraldBrush : _cyanBrush;
                coneLabel = inCone ? "IN CONE (" + FormatDouble(deg, "F0") + " deg)" : FormatDouble(deg, "F0") + " deg";
                double vx = cx + sx * r;
                double vy = cy - sy * r;
                AddLine(_polarCanvas, cx, cy, vx, vy, coneCol, 2.5, false);
                AddDot(_polarCanvas, vx, vy, 5.0, coneCol);
            }
            AddCenteredText(_polarCanvas, coneLabel, cx, 6, 9, coneCol, true);
        }

        private void DrawAttitudeCanvas(Dictionary<string, object> last)
        {
            _attitudeCanvas.Children.Clear();
            double w = _attitudeCanvas.ActualWidth;
            double h = _attitudeCanvas.ActualHeight;
            if (w < 80 || h < 50 || last == null) return;

            double wx = GetDouble(last, "rl_air_wx", 0.0);
            double wy = GetDouble(last, "rl_air_wy", 0.0);
            double wz = GetDouble(last, "rl_air_wz", 0.0);
            double wNorm = GetDouble(last, "rl_omega_norm", 0.0);
            double pitchDeg = GetDouble(last, "rl_pitch_angle_deg", 0.0);
            double posZ = GetDouble(last, "rl_pos_z", 0.0);

            double pad = 10;
            double colW = (w - pad * 3.0) * 0.5;
            double step = Math.Max(22.0, (h - 14.0) / 2.2);

            DrawBar(_attitudeCanvas, pad, 8, colW, "||omega|| " + FormatDouble(wNorm, "F2") + "/5.50", wNorm / 5.5, _cyanBrush);
            DrawBar(_attitudeCanvas, pad * 2.0 + colW, 8, colW, "ROLL wx " + FormatDouble(wx, "F2"), Math.Abs(wx) / 5.5, _emeraldBrush);
            DrawBar(_attitudeCanvas, pad, 8 + step, colW, "PITCH wy " + FormatDouble(wy, "F2") + " (" + FormatDouble(pitchDeg, "F0") + " deg)", Math.Abs(wy) / 5.5, _amberBrush);
            DrawBar(_attitudeCanvas, pad * 2.0 + colW, 8 + step, colW, "YAW wz " + FormatDouble(wz, "F2") + " | Z=" + FormatDouble(posZ, "F0") + " uu", Math.Abs(wz) / 5.5, _violetBrush);
        }

        private void DrawScopeCanvas()
        {
            _scopeCanvas.Children.Clear();
            double w = _scopeCanvas.ActualWidth;
            double h = _scopeCanvas.ActualHeight;
            if (w < 60 || h < 50) return;

            double topPad = 20.0;
            double botPad = 12.0;
            double plotH = h - topPad - botPad;

            for (int g = 0; g <= 3; g++)
            {
                double gy = topPad + (plotH * g) / 3.0;
                AddLine(_scopeCanvas, 34, gy, w - 8, gy, _gridBrush, 1.0, g != 0 && g != 3);
                string dtLab = FormatDouble(12.0 - g * 4.0, "F0");
                TextBlock lb = new TextBlock { Text = dtLab, FontFamily = _monoFont, FontSize = 9, Foreground = _amberBrush };
                Canvas.SetLeft(lb, 6);
                Canvas.SetTop(lb, gy - 6);
                _scopeCanvas.Children.Add(lb);
            }

            TextBlock legend = new TextBlock
            {
                Text = "AMBER: dt (ms) [FIXED 0..12]     |     CYAN: d(steer)/dt [FIXED -25..+25 1/s]",
                FontFamily = _monoFont,
                FontSize = 10,
                FontWeight = FontWeights.Bold,
                Foreground = _mutedBrush
            };
            Canvas.SetLeft(legend, 36);
            Canvas.SetTop(legend, 3);
            _scopeCanvas.Children.Add(legend);

            if (_dtHist.Count >= 2)
            {
                double xStart = 34.0;
                double plotW = Math.Max(10.0, w - 42.0);
                Polyline dtLine = new Polyline { Stroke = _amberBrush, StrokeThickness = 2.0 };
                Polyline d1Line = new Polyline { Stroke = _cyanBrush, StrokeThickness = 1.8 };
                for (int i = 0; i < _dtHist.Count; i++)
                {
                    double x = xStart + (i / (double)(_dtHist.Count - 1)) * plotW;
                    double dtNorm = Clamp(_dtHist[i] / 12.0, 0.0, 1.0);
                    dtLine.Points.Add(new Point(x, topPad + plotH * (1.0 - dtNorm)));

                    double d1Norm = Clamp(_d1Hist[i] / 25.0, -1.0, 1.0);
                    d1Line.Points.Add(new Point(x, topPad + plotH * 0.5 - d1Norm * (plotH * 0.45)));
                }
                _scopeCanvas.Children.Add(dtLine);
                _scopeCanvas.Children.Add(d1Line);
            }
        }

        private void DrawBar(Canvas c, double x, double y, double w, string label, double ratio, Brush fill)
        {
            TextBlock tb = new TextBlock { Text = label, FontFamily = _monoFont, FontSize = 9.5, Foreground = _fgBrush };
            Canvas.SetLeft(tb, x);
            Canvas.SetTop(tb, y);
            c.Children.Add(tb);

            Rectangle bg = new Rectangle { Width = Math.Max(10, w), Height = 6, Fill = _gridBrush, RadiusX = 3, RadiusY = 3 };
            Canvas.SetLeft(bg, x);
            Canvas.SetTop(bg, y + 14);
            c.Children.Add(bg);

            Rectangle fg = new Rectangle { Width = Math.Max(0, w * Clamp(ratio, 0.0, 1.0)), Height = 6, Fill = fill, RadiusX = 3, RadiusY = 3 };
            Canvas.SetLeft(fg, x);
            Canvas.SetTop(fg, y + 14);
            c.Children.Add(fg);
        }

        private void DrawArc(Canvas c, double cx, double cy, double r, double startDeg, double endDeg, Brush stroke, double thickness)
        {
            double a1 = startDeg * Math.PI / 180.0;
            double a2 = endDeg * Math.PI / 180.0;
            Point p1 = new Point(cx + r * Math.Cos(a1), cy + r * Math.Sin(a1));
            Point p2 = new Point(cx + r * Math.Cos(a2), cy + r * Math.Sin(a2));
            bool isLarge = (endDeg - startDeg) > 180.0;
            PathFigure pf = new PathFigure { StartPoint = p1, IsClosed = false };
            pf.Segments.Add(new ArcSegment(p2, new Size(r, r), 0.0, isLarge, SweepDirection.Clockwise, true));
            PathGeometry pg = new PathGeometry();
            pg.Figures.Add(pf);
            c.Children.Add(new System.Windows.Shapes.Path { Data = pg, Stroke = stroke, StrokeThickness = thickness });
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

        private void AddCenteredText(Canvas c, string text, double cx, double y, double size, Brush color, bool bold)
        {
            TextBlock tb = new TextBlock
            {
                Text = text,
                FontFamily = _monoFont,
                FontSize = size,
                FontWeight = bold ? FontWeights.Bold : FontWeights.Normal,
                Foreground = color,
                TextAlignment = TextAlignment.Center,
                Width = 140
            };
            Canvas.SetLeft(tb, cx - 70);
            Canvas.SetTop(tb, y);
            c.Children.Add(tb);
        }

        private void AddLine(Canvas c, double x1, double y1, double x2, double y2, Brush stroke, double thickness, bool dashed)
        {
            Line ln = new Line { X1 = x1, Y1 = y1, X2 = x2, Y2 = y2, Stroke = stroke, StrokeThickness = thickness };
            if (dashed) ln.StrokeDashArray = new DoubleCollection { 4.0, 4.0 };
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
