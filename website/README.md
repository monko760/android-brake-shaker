# Android Brake Shaker site

Static landing page. No build step. Served from GitHub Pages (`/docs` or `/website`
root — this folder is meant to be the Pages source).

```bash
python3 -m http.server 8765 --directory website
```

Download buttons point at GitHub Release assets (stable names that stay the same
across versions):

- https://github.com/monko760/android-brake-shaker/releases/latest/download/AndroidBrakeShaker-debug.apk
- https://github.com/monko760/android-brake-shaker/releases/latest/download/AndroidBrakeShaker-Setup.exe

Large binaries are **not** kept under this folder. Upload them to the Release.
