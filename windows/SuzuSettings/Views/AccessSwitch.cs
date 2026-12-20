using Microsoft.UI.Xaml.Controls;
using SuzuSettings.Services;

namespace SuzuSettings.Views;

internal static class AccessSwitch
{
    internal static void Bind(ToggleSwitch control, HardenedAccess.Feature feature, Action? changed = null)
    {
        control.IsOn = HardenedAccess.Enabled(feature);
        bool binding = false;
        control.Toggled += async (_, _) =>
        {
            if (binding) return;
            try
            {
                HardenedAccess.Set(feature, control.IsOn);
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                binding = true;
                control.IsOn = HardenedAccess.Enabled(feature);
                binding = false;
                await new ContentDialog
                {
                    XamlRoot = control.XamlRoot, Title = "无法保存权限设置",
                    Content = ex.Message, CloseButtonText = "关闭"
                }.ShowAsync();
                return;
            }
            changed?.Invoke();
        };
    }
}
