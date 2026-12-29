import ctypes
import os
import subprocess
import sys
import threading
import winreg
from ctypes import wintypes
from tkinter import messagebox
from typing import List, Optional, Tuple

import customtkinter as ctk


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

REG_PATH = r"SYSTEM\CurrentControlSet\Services\i8042prt"
REG_VALUE_NAME = "Start"

SERVICE_ENABLED = 3       # SERVICE_DEMAND_START
SERVICE_DISABLED = 4      # SERVICE_DISABLED

RIDI_DEVICENAME = 0x20000007
RIM_TYPEKEYBOARD = 1
UINT_ERROR = 0xFFFFFFFF

APP_ID = "sssnix.KB-Switcher.v1.2"


STRINGS = {
    "en": {
        "title": "KB-Switcher",
        "header": "Keyboard Control",
        "status_active": "● ACTIVE",
        "status_disabled": "○ DISABLED",
        "switch_on": "Enabled",
        "switch_off": "Disabled",
        "hint": "Reboot required to apply changes",
        "working": "Working...",
        "warn_title": "Warning",
        "warn_text": (
            "Only {count} external keyboard device(s) detected:\n{devices}\n\n"
            "Device detection is not perfect. The list may include keyboard "
            "interfaces rather than separate physical keyboards.\n\n"
            "If you do not have a working external keyboard, you may lose "
            "the ability to type.\n\nProceed with disabling the internal "
            "PS/2 keyboard driver?"
        ),
        "no_ext_kb": "No external keyboard devices detected.",
        "error_admin": "Administrator rights are required. Run the app as Administrator.",
        "error_registry": "Could not access the registry:\n{error}",
        "reboot_prompt": "A reboot is required to apply this change.\nReboot now?",
        "rebooting": "Rebooting...",
        "uac_failed": "Could not request administrator permissions.",
        "uac_cancelled": "Administrator permission was not granted.",
    },
    "ru": {
        "title": "KB-Switcher",
        "header": "Управление клавиатурой",
        "status_active": "● АКТИВНА",
        "status_disabled": "○ ОТКЛЮЧЕНА",
        "switch_on": "Включена",
        "switch_off": "Выключена",
        "hint": "Для применения изменений требуется перезагрузка",
        "working": "Выполнение...",
        "warn_title": "Внимание",
        "warn_text": (
            "Обнаружено внешних клавиатурных устройств: {count}\n{devices}\n\n"
            "Обнаружение не абсолютно точное: в списке могут быть отдельные "
            "интерфейсы клавиатуры, а не отдельные физические устройства.\n\n"
            "Если у вас нет работающей внешней клавиатуры, вы можете потерять "
            "возможность вводить текст.\n\n"
            "Продолжить отключение драйвера встроенной PS/2-клавиатуры?"
        ),
        "no_ext_kb": "Внешние клавиатурные устройства не обнаружены.",
        "error_admin": "Требуются права администратора. Запустите приложение от имени администратора.",
        "error_registry": "Не удалось получить доступ к реестру:\n{error}",
        "reboot_prompt": "Для применения изменений требуется перезагрузка.\nПерезагрузить сейчас?",
        "rebooting": "Перезагрузка...",
        "uac_failed": "Не удалось запросить права администратора.",
        "uac_cancelled": "Права администратора не были предоставлены.",
    },
}


def detect_language() -> str:
    """Use the Windows UI language; fall back to environment variables."""
    try:
        lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        if lang_id & 0x03FF == 0x19:  # LANG_RUSSIAN
            return "ru"
    except Exception:
        pass

    env_language = (os.getenv("LANG", "") + os.getenv("LANGUAGE", "")).lower()
    return "ru" if env_language.startswith("ru") or "ru_" in env_language else "en"


DEFAULT_LANG = detect_language()


def resource_path(relative_path: str) -> str:
    """Return a resource path for development and PyInstaller builds."""
    base_path = getattr(sys, "_MEIPASS", os.path.abspath("."))
    return os.path.join(base_path, relative_path)


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def set_app_id() -> None:
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


def relaunch_as_admin() -> bool:
    """
    Relaunch the current script or frozen EXE with an elevated token.
    Returns False if the elevation request could not be started.
    """
    shell_execute = ctypes.windll.shell32.ShellExecuteW
    shell_execute.argtypes = [
        wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR,
        wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_int
    ]
    shell_execute.restype = wintypes.HINSTANCE

    if getattr(sys, "frozen", False):
        executable = sys.executable
        parameters = subprocess.list2cmdline(sys.argv[1:])
    else:
        executable = sys.executable
        if os.path.basename(executable).lower() == "python.exe":
            executable = os.path.join(os.path.dirname(executable), "pythonw.exe")
        script_path = os.path.abspath(sys.argv[0])
        parameters = subprocess.list2cmdline([script_path, *sys.argv[1:]])

    result = shell_execute(None, "runas", executable, parameters, None, 1)
    return int(result) > 32


# ---------------------------------------------------------------------------
# Raw Input structures and API declarations
# ---------------------------------------------------------------------------

class RAWINPUTDEVICELIST(ctypes.Structure):
    _fields_ = [
        ("hDevice", wintypes.HANDLE),
        ("dwType", wintypes.DWORD),
    ]


def _configure_raw_input_api():
    user32 = ctypes.windll.user32

    user32.GetRawInputDeviceList.argtypes = [
        ctypes.POINTER(RAWINPUTDEVICELIST),
        ctypes.POINTER(wintypes.UINT),
        wintypes.UINT,
    ]
    user32.GetRawInputDeviceList.restype = wintypes.UINT

    user32.GetRawInputDeviceInfoW.argtypes = [
        wintypes.HANDLE,
        wintypes.UINT,
        wintypes.LPVOID,
        ctypes.POINTER(wintypes.UINT),
    ]
    user32.GetRawInputDeviceInfoW.restype = wintypes.UINT

    return user32


# ---------------------------------------------------------------------------
# System operations
# ---------------------------------------------------------------------------

class KeyboardService:
    """Registry and Windows Raw Input operations."""

    @staticmethod
    def get_keyboard_status() -> bool:
        """True means the i8042prt service is not explicitly disabled."""
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, REG_PATH, 0, winreg.KEY_READ
        ) as key:
            value, value_type = winreg.QueryValueEx(key, REG_VALUE_NAME)

        if value_type != winreg.REG_DWORD:
            raise OSError(f"Unexpected registry type for {REG_VALUE_NAME}: {value_type}")

        return value != SERVICE_DISABLED

    @staticmethod
    def set_keyboard_state(enabled: bool) -> Tuple[bool, Optional[str]]:
        value = SERVICE_ENABLED if enabled else SERVICE_DISABLED

        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, REG_PATH, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.SetValueEx(
                    key, REG_VALUE_NAME, 0, winreg.REG_DWORD, value
                )
            return True, None
        except Exception as exc:
            return False, str(exc)

    @staticmethod
    def get_external_keyboards() -> List[str]:
        """
        Enumerate Raw Input keyboard devices and return likely USB/HID devices.
        This is a precautionary check, not a guaranteed physical-device detector.
        """
        devices: List[str] = []
        seen = set()

        try:
            user32 = _configure_raw_input_api()
            count = wintypes.UINT(0)
            item_size = ctypes.sizeof(RAWINPUTDEVICELIST)

            result = user32.GetRawInputDeviceList(
                None, ctypes.byref(count), item_size
            )
            if result == UINT_ERROR or count.value == 0:
                return []

            raw_devices = (RAWINPUTDEVICELIST * count.value)()
            result = user32.GetRawInputDeviceList(
                raw_devices, ctypes.byref(count), item_size
            )
            if result == UINT_ERROR:
                return []

            for index in range(count.value):
                item = raw_devices[index]
                if item.dwType != RIM_TYPEKEYBOARD:
                    continue

                char_count = wintypes.UINT(0)
                result = user32.GetRawInputDeviceInfoW(
                    item.hDevice,
                    RIDI_DEVICENAME,
                    None,
                    ctypes.byref(char_count),
                )
                if result == UINT_ERROR or char_count.value == 0:
                    continue

                buffer = ctypes.create_unicode_buffer(char_count.value + 1)
                result = user32.GetRawInputDeviceInfoW(
                    item.hDevice,
                    RIDI_DEVICENAME,
                    ctypes.cast(buffer, wintypes.LPVOID),
                    ctypes.byref(char_count),
                )
                if result == UINT_ERROR:
                    continue

                device_path = buffer.value
                upper_path = device_path.upper()

                # Exclude the common built-in PS/2 keyboard identifiers.
                if "ACPI" in upper_path or "PNP0303" in upper_path:
                    continue

                # Keep likely external HID/USB keyboard devices.
                if "HID" not in upper_path and "USB" not in upper_path:
                    continue

                # Avoid showing duplicate paths.
                if device_path in seen:
                    continue
                seen.add(device_path)

                parts = device_path.split("#")
                device_id = parts[1] if len(parts) > 1 else device_path
                devices.append(f"- HID/USB keyboard device ({device_id})")

        except Exception:
            # Failure to enumerate devices must not crash the application.
            return []

        return devices

    @staticmethod
    def reboot_system() -> bool:
        """Ask Windows to reboot immediately."""
        try:
            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(
                ["shutdown", "/r", "/t", "0"],
                creationflags=creation_flags,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except Exception:
            return False


# ---------------------------------------------------------------------------
# Application UI
# ---------------------------------------------------------------------------

class KeyboardApp(ctk.CTk):
    def __init__(self, lang: str = DEFAULT_LANG):
        super().__init__()

        self.lang = lang if lang in STRINGS else "en"
        self.t = STRINGS[self.lang]
        self._is_working = False

        self.title(self.t["title"])
        self.resizable(False, False)

        icon_path = resource_path("icon.ico")
        if os.path.exists(icon_path):
            try:
                self.iconbitmap(icon_path)
            except Exception:
                pass

        window_width = 420
        window_height = 400
        x = (self.winfo_screenwidth() - window_width) // 2
        y = (self.winfo_screenheight() - window_height) // 2 - 50
        self.geometry(f"{window_width}x{window_height}+{x}+{y}")

        try:
            self.is_enabled = KeyboardService.get_keyboard_status()
        except Exception as exc:
            messagebox.showerror(
                self.t["error_registry"].format(error=exc), self.t["title"], parent=self
            )
            self.is_enabled = True

        self._setup_ui()
        self._update_ui_state()

    def _setup_ui(self) -> None:
        self.main_frame = ctk.CTkFrame(self, corner_radius=15)
        self.main_frame.pack(pady=20, padx=20, fill="both", expand=True)

        self.label = ctk.CTkLabel(
            self.main_frame,
            text=self.t["header"],
            font=("Segoe UI", 24, "bold"),
        )
        self.label.pack(pady=(25, 10))

        self.status_indicator = ctk.CTkLabel(
            self.main_frame, text="", font=("Segoe UI", 16, "bold")
        )
        self.status_indicator.pack(pady=5)

        self.switch_var = ctk.BooleanVar(value=self.is_enabled)
        self.switch = ctk.CTkSwitch(
            self.main_frame,
            text="",
            command=self._on_switch_toggle,
            variable=self.switch_var,
            font=("Segoe UI", 16),
            switch_width=60,
            switch_height=30,
            corner_radius=15,
        )
        self.switch.pack(pady=30)

        self.spinner = ctk.CTkProgressBar(
            self.main_frame, mode="indeterminate", width=200
        )

        self.hint = ctk.CTkLabel(
            self.main_frame,
            text=self.t["hint"],
            font=("Segoe UI", 11, "italic"),
            text_color="gray",
        )
        self.hint.pack(side="bottom", pady=15)

    def _update_ui_state(self) -> None:
        if self._is_working:
            self.status_indicator.configure(
                text=self.t["working"], text_color="#f39c12"
            )
            self.switch.configure(state="disabled", text="")
            if not self.spinner.winfo_ismapped():
                self.spinner.pack(pady=10)
                self.spinner.start()
            return

        self.spinner.stop()
        self.spinner.pack_forget()
        self.switch.configure(state="normal")

        if self.is_enabled:
            status_text = self.t["status_active"]
            switch_text = self.t["switch_on"]
            color = "#2ecc71"
        else:
            status_text = self.t["status_disabled"]
            switch_text = self.t["switch_off"]
            color = "#e74c3c"

        self.status_indicator.configure(text=status_text, text_color=color)
        self.switch.configure(text=switch_text)

    def _set_working(self, working: bool) -> None:
        self._is_working = working
        self._update_ui_state()

    def _on_switch_toggle(self) -> None:
        if self._is_working:
            return

        target_state = bool(self.switch_var.get())

        if not target_state:
            self._set_working(True)
            threading.Thread(
                target=self._safety_check_worker,
                args=(target_state,),
                daemon=True,
            ).start()
        else:
            self._apply_changes(target_state)

    def _safety_check_worker(self, target_state: bool) -> None:
        devices = KeyboardService.get_external_keyboards()
        try:
            self.after(
                0,
                lambda: self._show_warning_dialog(devices, target_state),
            )
        except RuntimeError:
            pass

    def _show_warning_dialog(
        self, devices: List[str], target_state: bool
    ) -> None:
        self._set_working(False)

        proceed = True
        if len(devices) <= 1:
            device_text = "\n".join(devices) if devices else self.t["no_ext_kb"]
            proceed = messagebox.askyesno(
                self.t["warn_title"],
                self.t["warn_text"].format(
                    count=len(devices), devices=device_text
                ),
                parent=self,
            )

        if not proceed:
            self.switch_var.set(self.is_enabled)
            self._update_ui_state()
            return

        self._apply_changes(target_state)

    def _apply_changes(self, state: bool) -> None:
        if self._is_working:
            return

        self._set_working(True)

        def worker() -> None:
            success, error = KeyboardService.set_keyboard_state(state)
            try:
                self.after(
                    0,
                    lambda: self._on_apply_result(success, error, state),
                )
            except RuntimeError:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _on_apply_result(
        self, success: bool, error: Optional[str], state: bool
    ) -> None:
        self._set_working(False)

        if not success:
            error_text = error or "Unknown error"
            if "denied" in error_text.lower() or "access is denied" in error_text.lower():
                title = self.t["error_admin"]
            else:
                title = self.t["title"]

            messagebox.showerror(
                title,
                self.t["error_registry"].format(error=error_text),
                parent=self,
            )
            self.switch_var.set(self.is_enabled)
            self._update_ui_state()
            return

        self.is_enabled = state
        self.switch_var.set(state)
        self._update_ui_state()

        # Both enabling and disabling the driver require a reboot.
        answer = messagebox.askyesno(
            self.t["warn_title"], self.t["reboot_prompt"], parent=self
        )
        if answer:
            self.hint.configure(
                text=self.t["rebooting"], text_color="#e74c3c"
            )
            self.update_idletasks()
            if not KeyboardService.reboot_system():
                self.hint.configure(text=self.t["hint"], text_color="gray")
                messagebox.showerror(
                    self.t["title"],
                    "Windows could not start the reboot process.",
                    parent=self,
                )


def main() -> None:
    set_app_id()

    if not is_admin():
        if not relaunch_as_admin():
            # A UAC cancellation or ShellExecute failure leaves the app un-elevated.
            try:
                ctypes.windll.user32.MessageBoxW(
                    None,
                    STRINGS[DEFAULT_LANG]["uac_failed"],
                    STRINGS[DEFAULT_LANG]["title"],
                    0x10,
                )
            except Exception:
                pass
        return

    ctk.set_appearance_mode("System")
    ctk.set_default_color_theme("blue")

    app = KeyboardApp()
    app.mainloop()


if __name__ == "__main__":
    main()
