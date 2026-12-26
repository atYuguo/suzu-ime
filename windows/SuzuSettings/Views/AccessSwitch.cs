using Microsoft.UI.Xaml.Controls;
using SuzuSettings.Services;

namespace SuzuSettings.Views;

internal static class AccessSwitch
{
    internal static void Bind(ToggleSwitch control, HardenedAccess.Feature feature, Action? changed = null)
    {
        control.IsOn = HardenedAccess.Enabled(feature);
        bool binding = false;
        if (feature == HardenedAccess.Feature.Internet)
        {
            // 在“高级与诊断”上方打开向导时，同步向导里给出的授权。
            void Refresh(bool enabled)
            {
                binding = true;
                control.IsOn = enabled;
                binding = false;
            }
            control.Loaded += (_, _) =>
            {
                Refresh(HardenedAccess.Internet);
                HardenedAccess.InternetChanged += Refresh;
            };
            control.Unloaded += (_, _) => HardenedAccess.InternetChanged -= Refresh;
        }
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
                await AppDialog.ShowAsync(new ContentDialog
                {
                    XamlRoot = control.XamlRoot, Title = "无法保存权限设置",
                    Content = ex.Message, CloseButtonText = "关闭"
                });
                return;
            }
            changed?.Invoke();
        };
    }
}
