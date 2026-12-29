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

# Exact touchpad device reported by Get-PnpDevice on the user's laptop.
TOUCHPAD_INSTANCE_ID = r"HID\PNP0C50&COL02\4&16F1EAF4&0&0001"

# Service Control Manager constants. We use these to inspect the currently
# loaded driver, rather than assuming that a registry edit applies immediately.
SC_MANAGER_CONNECT = 0x0001
SERVICE_QUERY_STATUS = 0x0004
SC_STATUS_PROCESS_INFO = 0


class SERVICE_STATUS_PROCESS(ctypes.Structure):
    _fields_ = [
        ("dwServiceType", wintypes.DWORD),
        ("dwCurrentState", wintypes.DWORD),
        ("dwControlsAccepted", wintypes.DWORD),
        ("dwWin32ExitCode", wintypes.DWORD),
        ("dwServiceSpecificExitCode", wintypes.DWORD),
        ("dwCheckPoint", wintypes.DWORD),
        ("dwWaitHint", wintypes.DWORD),
        ("dwProcessId", wintypes.DWORD),
        ("dwServiceFlags", wintypes.DWORD),
    ]


SERVICE_STOPPED = 1
SERVICE_RUNNING = 4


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
        "touchpad_caption": "TOUCHPAD",
        "touchpad_active": "Touchpad is enabled",
        "touchpad_disabled": "Touchpad is disabled",
        "touchpad_unknown": "Could not determine touchpad state",
        "touchpad_working": "Changing touchpad state...",
        "touchpad_error": "Could not change touchpad state:\n{error}",
        "touchpad_confirm_disable": "Disable the touchpad? You may need an external mouse to turn it back on.",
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
        "touchpad_caption": "ТАЧПАД",
        "touchpad_active": "Тачпад включён",
        "touchpad_disabled": "Тачпад отключён",
        "touchpad_unknown": "Не удалось определить состояние тачпада",
        "touchpad_working": "Изменение состояния тачпада...",
        "touchpad_error": "Не удалось изменить состояние тачпада:\n{error}",
        "touchpad_confirm_disable": "Отключить тачпад? Для повторного включения может понадобиться внешняя мышь.",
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
    def get_runtime_keyboard_status() -> Optional[bool]:
        """
        Return the current i8042prt driver service state:
        True = running, False = stopped, None = status could not be queried.

        This is deliberately separate from the registry Start value, which
        only configures startup behaviour and does not prove the driver has
        already started or stopped in the current Windows session.
        """
        advapi32 = ctypes.windll.advapi32

        advapi32.OpenSCManagerW.argtypes = [
            wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD
        ]
        advapi32.OpenSCManagerW.restype = wintypes.HANDLE

        advapi32.OpenServiceW.argtypes = [
            wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD
        ]
        advapi32.OpenServiceW.restype = wintypes.HANDLE

        advapi32.QueryServiceStatusEx.argtypes = [
            wintypes.HANDLE,
            wintypes.INT,
            wintypes.LPVOID,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        advapi32.QueryServiceStatusEx.restype = wintypes.BOOL

        advapi32.CloseServiceHandle.argtypes = [wintypes.HANDLE]
        advapi32.CloseServiceHandle.restype = wintypes.BOOL

        scm = advapi32.OpenSCManagerW(None, None, SC_MANAGER_CONNECT)
        if not scm:
            return None

        service = None
        try:
            service = advapi32.OpenServiceW(
                scm, "i8042prt", SERVICE_QUERY_STATUS
            )
            if not service:
                return None

            status = SERVICE_STATUS_PROCESS()
            bytes_needed = wintypes.DWORD(0)
            ok = advapi32.QueryServiceStatusEx(
                service,
                SC_STATUS_PROCESS_INFO,
                ctypes.byref(status),
                ctypes.sizeof(status),
                ctypes.byref(bytes_needed),
            )
            if not ok:
                return None

            if status.dwCurrentState == SERVICE_RUNNING:
                return True
            if status.dwCurrentState == SERVICE_STOPPED:
                return False
            # Start-pending, stop-pending, paused, etc. are not a stable state.
            return None
        finally:
            if service:
                advapi32.CloseServiceHandle(service)
            advapi32.CloseServiceHandle(scm)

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
    def _run_powershell(script: str) -> subprocess.CompletedProcess:
        """Run a short PowerShell command without opening a console window."""
        encoded = __import__("base64").b64encode(
            script.encode("utf-16le")
        ).decode("ascii")
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        return subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            creationflags=creation_flags,
        )

    @classmethod
    def get_touchpad_status(cls) -> Optional[bool]:
        """Return True if enabled, False if PnP-disabled, None if unknown."""
        script = (
            "$d = Get-PnpDevice -InstanceId '" + TOUCHPAD_INSTANCE_ID + "' -ErrorAction Stop; "
            "$p = Get-PnpDeviceProperty -InstanceId '" + TOUCHPAD_INSTANCE_ID + "' "
            "-KeyName 'DEVPKEY_Device_ProblemCode' -ErrorAction SilentlyContinue; "
            "if ($null -eq $p) { Write-Output 'UNKNOWN' } "
            "elseif ([int]$p.Data -eq 22) { Write-Output 'DISABLED' } "
            "elseif ([int]$p.Data -eq 0) { Write-Output 'ENABLED' } "
            "else { Write-Output ('PROBLEM:' + [int]$p.Data) }"
        )
        try:
            result = cls._run_powershell(script)
            if result.returncode != 0:
                return None
            output = result.stdout.strip().splitlines()[-1].strip() if result.stdout.strip() else ""
            if output == "ENABLED":
                return True
            if output == "DISABLED":
                return False
            return None
        except Exception:
            return None

    @classmethod
    def set_touchpad_status(cls, enabled: bool) -> Tuple[bool, Optional[str]]:
        cmd = "Enable-PnpDevice" if enabled else "Disable-PnpDevice"
        script = (
            f"{cmd} -InstanceId '{TOUCHPAD_INSTANCE_ID}' -Confirm:$false -ErrorAction Stop; "
            "Start-Sleep -Milliseconds 700; "
            "$p = Get-PnpDeviceProperty -InstanceId '" + TOUCHPAD_INSTANCE_ID + "' "
            "-KeyName 'DEVPKEY_Device_ProblemCode' -ErrorAction SilentlyContinue; "
            "if ($null -eq $p) { exit 3 }; "
            "if (([int]$p.Data -eq 22) -ne " + ("$true" if not enabled else "$false") + ") { exit 4 }; exit 0"
        )
        try:
            result = cls._run_powershell(script)
            if result.returncode == 0:
                return True, None
            detail = result.stderr.strip() or result.stdout.strip() or f"PowerShell exit code: {result.returncode}"
            return False, detail
        except Exception as exc:
            return False, str(exc)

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
    """Modern compact interface for KB-Switcher."""

    FONT_FAMILY = "Aptos"
    BG = "#0B1220"
    SURFACE = "#121D2E"
    SURFACE_ALT = "#172438"
    BORDER = "#26364B"
    TEXT = "#F3F6FB"
    MUTED = "#91A1B7"
    ACCENT = "#48C7B5"
    GREEN = "#42D6A4"
    RED = "#FF6B78"
    AMBER = "#F4B860"

    def __init__(self, lang: str = DEFAULT_LANG):
        super().__init__()

        self.lang = lang if lang in STRINGS else "en"
        self.t = self._make_strings()
        self._is_working = False

        self.title(self.t["title"])
        self.resizable(False, False)
        self.configure(fg_color=self.BG)

        icon_path = resource_path("icon.ico")
        if os.path.exists(icon_path):
            try:
                self.iconbitmap(icon_path)
            except Exception:
                pass

        window_width, window_height = 460, 650
        x = (self.winfo_screenwidth() - window_width) // 2
        y = (self.winfo_screenheight() - window_height) // 2 - 35
        self.geometry(f"{window_width}x{window_height}+{x}+{y}")

        self.font_small = ctk.CTkFont(family=self.FONT_FAMILY, size=11)
        self.font_heading = ctk.CTkFont(
            family=self.FONT_FAMILY, size=25, weight="bold"
        )
        self.font_brand = ctk.CTkFont(
            family=self.FONT_FAMILY, size=12, weight="bold"
        )
        self.font_status = ctk.CTkFont(
            family=self.FONT_FAMILY, size=18, weight="bold"
        )

        # Registry value = desired state after the next boot.
        try:
            self.configured_enabled = KeyboardService.get_keyboard_status()
        except Exception as exc:
            messagebox.showerror(
                self.t["title"],
                self.t["error_registry"].format(error=exc),
                parent=self,
            )
            self.configured_enabled = True

        # SCM status = state of the driver in the current Windows session.
        self.runtime_enabled = KeyboardService.get_runtime_keyboard_status()
        self.touchpad_enabled = KeyboardService.get_touchpad_status()

        self._setup_ui()
        self._update_ui_state()

    def _make_strings(self):
        strings = dict(STRINGS[self.lang])
        if self.lang == "ru":
            strings.update({
                "card_title": "СОСТОЯНИЕ В ТЕКУЩЕМ СЕАНСЕ",
                "runtime_active": "Встроенная клавиатура активна",
                "runtime_disabled": "Встроенная клавиатура неактивна",
                "runtime_unknown": "Не удалось определить состояние",
                "pending": "Изменение сохранено. Требуется перезагрузка.",
                "no_pending": "Состояние соответствует текущей настройке.",
                "working": "Сохранение настройки...",
                "switch_caption": "ВСТРОЕННАЯ КЛАВИАТУРА",
            })
        else:
            strings.update({
                "card_title": "CURRENT SESSION STATUS",
                "runtime_active": "Internal keyboard is active",
                "runtime_disabled": "Internal keyboard is inactive",
                "runtime_unknown": "Could not determine current state",
                "pending": "Setting saved. Restart required to apply it.",
                "no_pending": "Current state matches the saved setting.",
                "working": "Saving setting...",
                "switch_caption": "INTERNAL KEYBOARD",
            })
        return strings

    def _setup_ui(self) -> None:
        self.main_frame = ctk.CTkFrame(
            self,
            fg_color=self.SURFACE,
            corner_radius=22,
            border_width=1,
            border_color=self.BORDER,
        )
        self.main_frame.pack(fill="both", expand=True, padx=18, pady=18)

        top_row = ctk.CTkFrame(self.main_frame, fg_color="transparent")
        top_row.pack(fill="x", padx=24, pady=(22, 0))

        brand_icon = ctk.CTkLabel(
            top_row,
            text="⌨",
            width=38,
            height=38,
            corner_radius=12,
            fg_color=self.SURFACE_ALT,
            text_color=self.ACCENT,
            font=ctk.CTkFont(
                family=self.FONT_FAMILY, size=20, weight="bold"
            ),
        )
        brand_icon.pack(side="left")

        brand_text = ctk.CTkFrame(top_row, fg_color="transparent")
        brand_text.pack(side="left", padx=(11, 0))

        ctk.CTkLabel(
            brand_text,
            text="KB-SWITCHER",
            font=self.font_brand,
            text_color=self.MUTED,
        ).pack(anchor="w")

        ctk.CTkLabel(
            brand_text,
            text=self.t["header"],
            font=self.font_heading,
            text_color=self.TEXT,
        ).pack(anchor="w", pady=(1, 0))

        # One status card and exactly one state text.
        self.status_card = ctk.CTkFrame(
            self.main_frame,
            fg_color=self.SURFACE_ALT,
            corner_radius=17,
            border_width=1,
            border_color=self.BORDER,
        )
        self.status_card.pack(fill="x", padx=22, pady=(27, 0))

        ctk.CTkLabel(
            self.status_card,
            text=self.t["card_title"],
            font=self.font_small,
            text_color=self.MUTED,
        ).pack(anchor="w", padx=18, pady=(16, 5))

        self.status_indicator = ctk.CTkLabel(
            self.status_card,
            text="",
            font=self.font_status,
            text_color=self.TEXT,
            anchor="w",
            justify="left",
            wraplength=340,
        )
        self.status_indicator.pack(
            anchor="w", fill="x", padx=18, pady=(0, 17)
        )

        switch_area = ctk.CTkFrame(
            self.main_frame, fg_color="transparent"
        )
        switch_area.pack(fill="x", padx=22, pady=(25, 0))

        ctk.CTkLabel(
            switch_area,
            text=self.t["switch_caption"],
            font=self.font_small,
            text_color=self.MUTED,
        ).pack(pady=(0, 13))

        self.switch_var = ctk.BooleanVar(value=self.configured_enabled)
        self.switch = ctk.CTkSwitch(
            switch_area,
            text="",
            command=self._on_switch_toggle,
            variable=self.switch_var,
            width=66,
            height=34,
            switch_width=58,
            switch_height=30,
            corner_radius=16,
            progress_color=self.ACCENT,
            button_color="#F4F7FA",
            button_hover_color="#DCE5EE",
            fg_color="#40516A",
        )
        self.switch.pack()  # No text or label underneath the switch.

        # Independent touchpad control card.
        self.touchpad_card = ctk.CTkFrame(
            self.main_frame, fg_color=self.SURFACE_ALT, corner_radius=17,
            border_width=1, border_color=self.BORDER,
        )
        self.touchpad_card.pack(fill="x", padx=22, pady=(22, 0))
        ctk.CTkLabel(
            self.touchpad_card, text=self.t["touchpad_caption"],
            font=self.font_small, text_color=self.MUTED,
        ).pack(anchor="w", padx=18, pady=(14, 4))
        self.touchpad_status = ctk.CTkLabel(
            self.touchpad_card, text="", font=ctk.CTkFont(
                family=self.FONT_FAMILY, size=16, weight="bold"
            ), text_color=self.TEXT, anchor="w",
        )
        self.touchpad_status.pack(anchor="w", padx=18, pady=(0, 7))
        self.touchpad_var = ctk.BooleanVar(value=self.touchpad_enabled is True)
        self.touchpad_switch = ctk.CTkSwitch(
            self.touchpad_card, text="", variable=self.touchpad_var,
            command=self._on_touchpad_toggle, width=66, height=34,
            switch_width=58, switch_height=30, corner_radius=16,
            progress_color=self.ACCENT, button_color="#F4F7FA",
            button_hover_color="#DCE5EE", fg_color="#40516A",
        )
        self.touchpad_switch.pack(pady=(0, 13))

        self.spinner = ctk.CTkProgressBar(
            self.main_frame,
            mode="indeterminate",
            width=180,
            height=4,
            corner_radius=4,
            progress_color=self.ACCENT,
            fg_color=self.SURFACE_ALT,
        )

        self.info_card = ctk.CTkFrame(
            self.main_frame,
            fg_color="#101A29",
            corner_radius=13,
            border_width=1,
            border_color=self.BORDER,
        )
        self.info_card.pack(
            fill="x", padx=22, side="bottom", pady=(20, 18)
        )

        ctk.CTkLabel(
            self.info_card,
            text="↻",
            text_color=self.ACCENT,
            font=ctk.CTkFont(
                family=self.FONT_FAMILY, size=19, weight="bold"
            ),
            width=24,
        ).pack(side="left", padx=(13, 5), pady=12)

        self.hint = ctk.CTkLabel(
            self.info_card,
            text="",
            font=self.font_small,
            text_color=self.MUTED,
            justify="left",
            anchor="w",
            wraplength=315,
        )
        self.hint.pack(
            side="left", padx=(2, 12), pady=12,
            fill="x", expand=True
        )

    def _has_pending_change(self) -> bool:
        # If runtime state cannot be queried, don't claim the requested setting
        # is already active. The hint will explicitly say a restart is needed.
        return (
            self.runtime_enabled is None
            or self.runtime_enabled != self.configured_enabled
        )

    def _update_ui_state(self) -> None:
        if self._is_working:
            self.status_indicator.configure(
                text=self.t["working"],
                text_color=self.AMBER,
            )
            self.switch.configure(state="disabled")
            self.touchpad_switch.configure(state="disabled")
            self.touchpad_status.configure(text=self.t["touchpad_working"], text_color=self.AMBER)
            self.hint.configure(
                text=self.t["pending"],
                text_color=self.AMBER,
            )
            if not self.spinner.winfo_ismapped():
                self.spinner.pack(pady=(13, 0))
                self.spinner.start()
            return

        self.spinner.stop()
        self.spinner.pack_forget()
        self.switch.configure(state="normal")
        self.touchpad_switch.configure(state="normal")

        if self.touchpad_enabled is True:
            self.touchpad_status.configure(text=self.t["touchpad_active"], text_color=self.GREEN)
            self.touchpad_var.set(True)
        elif self.touchpad_enabled is False:
            self.touchpad_status.configure(text=self.t["touchpad_disabled"], text_color=self.RED)
            self.touchpad_var.set(False)
        else:
            self.touchpad_status.configure(text=self.t["touchpad_unknown"], text_color=self.AMBER)
            self.touchpad_var.set(False)

        if self.runtime_enabled is True:
            status_text = self.t["runtime_active"]
            status_color = self.GREEN
        elif self.runtime_enabled is False:
            status_text = self.t["runtime_disabled"]
            status_color = self.RED
        else:
            status_text = self.t["runtime_unknown"]
            status_color = self.AMBER

        self.status_indicator.configure(
            text=status_text,
            text_color=status_color,
        )

        if self._has_pending_change():
            self.hint.configure(
                text=self.t["pending"],
                text_color=self.AMBER,
            )
        else:
            self.hint.configure(
                text=self.t["no_pending"],
                text_color=self.MUTED,
            )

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
            device_text = (
                "\n".join(devices) if devices else self.t["no_ext_kb"]
            )
            proceed = messagebox.askyesno(
                self.t["warn_title"],
                self.t["warn_text"].format(
                    count=len(devices), devices=device_text
                ),
                parent=self,
            )

        if not proceed:
            self.switch_var.set(self.configured_enabled)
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
            messagebox.showerror(
                self.t["title"],
                self.t["error_registry"].format(error=error_text),
                parent=self,
            )
            self.switch_var.set(self.configured_enabled)
            self._update_ui_state()
            return

        # The registry now contains the desired state for the NEXT boot.
        # Do not change runtime_enabled: the driver in this Windows session
        # has not been restarted and may still be active/inactive as before.
        self.configured_enabled = state
        self.switch_var.set(state)

        # Refresh the live service state independently; never infer it from
        # the registry value that was just changed.
        self.runtime_enabled = KeyboardService.get_runtime_keyboard_status()
        self._update_ui_state()

        answer = messagebox.askyesno(
            self.t["warn_title"],
            self.t["reboot_prompt"],
            parent=self,
        )
        if answer:
            self.hint.configure(
                text=self.t["rebooting"],
                text_color=self.RED,
            )
            self.update_idletasks()
            if not KeyboardService.reboot_system():
                messagebox.showerror(
                    self.t["title"],
                    "Windows could not start the reboot process.",
                    parent=self,
                )
                self._update_ui_state()

    def _on_touchpad_toggle(self) -> None:
        if self._is_working:
            return
        target_state = bool(self.touchpad_var.get())
        if not target_state:
            proceed = messagebox.askyesno(
                self.t["warn_title"], self.t["touchpad_confirm_disable"], parent=self
            )
            if not proceed:
                self.touchpad_var.set(self.touchpad_enabled is True)
                return
        self._set_working(True)

        def worker() -> None:
            success, error = KeyboardService.set_touchpad_status(target_state)
            actual_state = KeyboardService.get_touchpad_status() if success else self.touchpad_enabled
            try:
                self.after(0, lambda: self._on_touchpad_result(success, error, target_state, actual_state))
            except RuntimeError:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _on_touchpad_result(
        self, success: bool, error: Optional[str], requested_state: bool,
        actual_state: Optional[bool],
    ) -> None:
        self._set_working(False)
        if not success:
            messagebox.showerror(
                self.t["title"],
                self.t["touchpad_error"].format(error=error or "Unknown error"),
                parent=self,
            )
            self.touchpad_var.set(self.touchpad_enabled is True)
            self._update_ui_state()
            return
        self.touchpad_enabled = actual_state
        self._update_ui_state()
        if actual_state is None or actual_state != requested_state:
            messagebox.showwarning(
                self.t["title"], self.t["touchpad_unknown"], parent=self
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
