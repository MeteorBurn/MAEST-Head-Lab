using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

namespace HeadLab
{
    static class LocalPicker
    {
        static readonly string[] Audio = { ".wav", ".aif", ".aiff", ".flac", ".mp3", ".ogg", ".m4a" };

        internal static string[] Files(IWin32Window owner, bool zip)
        {
            using (var dialog = new OpenFileDialog {
                Title = zip ? Window.Say("Подключить ZIP", "Attach ZIP") : Window.Say("Добавить треки", "Add tracks"),
                Filter = zip ? Window.Say("Голова MAEST", "MAEST head") + " (*.zip)|*.zip"
                    : Window.Say("Аудиофайлы", "Audio files") + "|*" + String.Join(";*", Audio),
                Multiselect = !zip, RestoreDirectory = true, CheckFileExists = true
            }) {
                return dialog.ShowDialog(owner) == DialogResult.OK ? dialog.FileNames : null;
            }
        }

        internal static string[] Scan(string folder, CancellationToken token)
        {
            var paths = new List<string>();
            var pending = new Stack<DirectoryInfo>();
            pending.Push(new DirectoryInfo(folder));
            while (pending.Count > 0) {
                token.ThrowIfCancellationRequested();
                var directory = pending.Pop();
                try {
                    foreach (var item in directory.EnumerateFileSystemInfos()) {
                        token.ThrowIfCancellationRequested();
                        if ((item.Attributes & FileAttributes.ReparsePoint) != 0) continue;
                        if (item is DirectoryInfo) pending.Push((DirectoryInfo)item);
                        else if (Array.Exists(Audio, ext => ext.Equals(item.Extension, StringComparison.OrdinalIgnoreCase)))
                            paths.Add(item.FullName);
                    }
                } catch (UnauthorizedAccessException) {
                    if (directory.FullName == folder) throw;
                } catch (IOException) {
                    if (directory.FullName == folder) throw;
                }
            }
            return paths.ToArray();
        }

        // .NET Framework's FolderBrowserDialog uses the legacy tree picker.
        // Declare the Windows shell interfaces in vtable order through the last call we use.
        [ComImport, Guid("D57C7288-D4AD-4768-BE02-9D969532D960"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IFileOpenDialog
        {
            [PreserveSig] int Show(IntPtr owner);
            void SetFileTypes(uint count, IntPtr types);
            void SetFileTypeIndex(uint index);
            void GetFileTypeIndex(out uint index);
            void Advise(IntPtr events, out uint cookie);
            void Unadvise(uint cookie);
            void SetOptions(uint options);
            void GetOptions(out uint options);
            void SetDefaultFolder(IntPtr folder);
            void SetFolder(IntPtr folder);
            void GetFolder(out IntPtr folder);
            void GetCurrentSelection(out IntPtr selection);
            void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string name);
            void GetFileName(out IntPtr name);
            void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string title);
            void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string label);
            void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string label);
            void GetResult(out IShellItem result);
        }

        [ComImport, Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IShellItem
        {
            void BindToHandler(IntPtr context, ref Guid handler, ref Guid iid, out IntPtr result);
            void GetParent(out IShellItem parent);
            void GetDisplayName(uint format, [MarshalAs(UnmanagedType.LPWStr)] out string name);
        }

        internal static string Folder(IWin32Window owner)
        {
            const uint NoChangeDir = 8, PickFolders = 0x20, ForceFileSystem = 0x40, PathMustExist = 0x800;
            const uint FileSystemPath = 0x80058000;
            var type = Type.GetTypeFromCLSID(new Guid("DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7"));
            var dialog = (IFileOpenDialog)Activator.CreateInstance(type);
            IShellItem item = null;
            try {
                uint options;
                dialog.GetOptions(out options);
                dialog.SetOptions(options | NoChangeDir | PickFolders | ForceFileSystem | PathMustExist);
                dialog.SetTitle(Window.Say("Добавить папку", "Add folder"));
                dialog.SetOkButtonLabel(Window.Say("Выбрать папку", "Select folder"));
                int hr = dialog.Show(owner.Handle);
                if (hr == unchecked((int)0x800704C7)) return null; // ERROR_CANCELLED
                Marshal.ThrowExceptionForHR(hr);
                dialog.GetResult(out item);
                string path;
                item.GetDisplayName(FileSystemPath, out path);
                return path;
            } finally {
                if (item != null) Marshal.ReleaseComObject(item);
                Marshal.ReleaseComObject(dialog);
            }
        }
    }
}
