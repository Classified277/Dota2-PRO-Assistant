using System.Windows;
using System.Windows.Controls;

namespace Dota2ProAssistant;

public partial class MainWindow : Window
{
    private static readonly string[] Pages =
    [
        "Главная", "Draft Assistant", "Player Analytics", "Smart Builds",
        "Replay Analyzer", "Performance", "Enemy Intelligence", "Настройки"
    ];

    public MainWindow()
    {
        InitializeComponent();
    }

    private void Navigate_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: string page } || !Pages.Contains(page))
            return;

        PageTitle.Text = page;
        PageSubtitle.Text = page == "Главная"
            ? "Твой игровой центр управления"
            : "Раздел подготовлен к подключению соответствующего .NET-модуля";

        foreach (var button in FindVisualChildren<Button>(this))
            button.Background = Equals(button.Tag, page)
                ? new System.Windows.Media.SolidColorBrush(
                    System.Windows.Media.Color.FromRgb(57, 36, 88))
                : (System.Windows.Media.Brush)FindResource("Surface2Brush");
    }

    private static IEnumerable<T> FindVisualChildren<T>(DependencyObject parent) where T : DependencyObject
    {
        for (var i = 0; i < System.Windows.Media.VisualTreeHelper.GetChildrenCount(parent); i++)
        {
            var child = System.Windows.Media.VisualTreeHelper.GetChild(parent, i);
            if (child is T typed)
                yield return typed;

            foreach (var descendant in FindVisualChildren<T>(child))
                yield return descendant;
        }
    }
}
