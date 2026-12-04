"""The tray's "Test a color" window. Prints each color you pick, and the light shows it.

It's a separate program because Tk and the tray icon don't share one well.
"""
import re
import tkinter as tk


def parse(text):
    """"#FF5400" or "255, 84, 0" -> (255, 84, 0), or None."""
    if re.fullmatch(r"\s*#?[0-9a-fA-F]{6}\s*", text):
        return tuple(bytes.fromhex(text.strip().lstrip("#")))
    rgb = tuple(map(int, re.findall(r"\d+", text)))
    return rgb if len(rgb) == 3 and max(rgb) <= 255 else None


def main():
    root = tk.Tk()
    root.title("Test a color")
    root.attributes("-topmost", True)
    root.resizable(False, False)
    channels = [tk.IntVar(root, v) for v in (255, 84, 0)]
    text = tk.StringVar(root, "#FF5400")
    shown = None

    def color():
        return "#%02X%02X%02X" % tuple(v.get() for v in channels)

    def typed(_):
        for channel, value in zip(channels, parse(text.get()) or ()):
            channel.set(value)

    def send():
        nonlocal shown
        if color() != shown:
            shown = color()
            try:
                print(shown, flush=True)
            except OSError:  # the light has quit
                root.destroy()
                return
        root.after(50, send)

    for row, (name, channel) in enumerate(zip(("Red", "Green", "Blue"), channels)):
        tk.Label(root, text=name).grid(row=row, column=0, padx=8, sticky="sw")
        tk.Scale(root, variable=channel, to=255, orient="horizontal", length=255,
                 command=lambda _: text.set(color())).grid(row=row, column=1, padx=8)
    tk.Label(root, text="RGB or hex").grid(row=3, column=0, padx=8, sticky="w")
    entry = tk.Entry(root, textvariable=text, width=16)
    entry.grid(row=3, column=1, padx=8, pady=8, sticky="w")
    entry.bind("<KeyRelease>", typed)
    send()
    root.mainloop()


if __name__ == "__main__":
    main()
