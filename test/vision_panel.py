"""Manual Windows integration fixture. No access to other windows, files or models."""
import ctypes
import os
import tkinter as tk


def main():
    if os.name == "nt":
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    root = tk.Tk()
    root.title("SkyUse Vision Labor")
    root.geometry("800x490+250+170")
    root.resizable(False, False)
    root.configure(background="#132435")
    tk.Label(root, text="Bildtest", font=("Segoe UI", -32, "bold"), fg="white",
             bg="#132435").pack(pady=(24, 16))
    canvas = tk.Canvas(root, width=720, height=236, bg="#f8fafc", highlightthickness=0)
    canvas.pack()
    status = tk.Label(root, text="Bereit", font=("Segoe UI", -26), fg="#ffffff", bg="#132435")
    status.pack(pady=(15, 8))
    # No accessibility labels, OCR targets or visible numbering inside the image.
    for shape, label in [
        (canvas.create_rectangle(60, 53, 190, 183, fill="#2463dc", outline=""), "Quadrat"),
        (canvas.create_polygon(292, 183, 428, 183, 360, 53, fill="#079660", outline=""), "Dreieck"),
        (canvas.create_oval(530, 53, 660, 183, fill="#e22547", outline=""), "Kreis"),
    ]:
        canvas.tag_bind(shape, "<Button-1>", lambda _, name=label: status.configure(text=name + " erkannt"))
    tk.Button(root, text="Zurücksetzen", font=("Segoe UI", -20),
              command=lambda: status.configure(text="Bereit")).pack()
    root.after(900_000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
