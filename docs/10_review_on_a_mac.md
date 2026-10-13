# 10. Looking at the review on another computer (Mac or Windows)

The review app runs on macOS, Windows and Linux. Another person can open
it to look at every candidate group: the stations, the map, the time series,
what the automated method did, the reviewer's decision and the merged record.
The 59 GB of GESLA-4.1 station files are not needed: a review-data package of
about 200 MB holds everything the app shows.

## What you need

- Access to this GitHub repository (it is private: accept the invitation from
  GitHub first).
- The review-data package `gesla-dedup-review-data.zip` (a download link from
  the repository owner).
- Python 3.10 or newer. Check in Terminal with `python3 --version`; if it is
  missing or older, install it from <https://www.python.org/downloads/macos/>.
- An internet connection the first time (to install Flask, pandas and NumPy).

## Steps on a Mac (Terminal, recommended)

1. Download the code: on the repository page click **Code**, then
   **Download ZIP**. It arrives as `gesla-dedup-main.zip` in Downloads.
   (With git: `git clone https://github.com/CoastalUCF/gesla-dedup.git`.)
2. Download `gesla-dedup-review-data.zip` into Downloads too.
3. Open **Terminal** and run:

```text
cd ~/Downloads
unzip -q gesla-dedup-main.zip
unzip -q gesla-dedup-review-data.zip -d gesla-dedup-main
cd gesla-dedup-main
bash run_review_app.command
```

The first start takes about a minute (it creates a private Python
environment in the folder and installs the libraries); the browser then opens
<http://127.0.0.1:5051>. Later, start it again with the last two commands, or
double-click `run_review_app.command`. Stop it by closing the Terminal window
or pressing Ctrl+C.

## Steps on a Mac (Finder only)

1. Double-click both zip files in Downloads: this gives the folders
   `gesla-dedup-main` and `gesla-dedup-review-data`.
2. In `gesla-dedup-main`, right-click `run_review_app.command` and choose
   **Open** (the first time macOS asks for confirmation because the file was
   downloaded). It finds `gesla-dedup-review-data` in Downloads, moves the data
   into place and starts the app.

If macOS says the file cannot be opened, use the Terminal steps above.

## Steps on Windows

1. Download both zips (code: **Code → Download ZIP** on the repository page;
   data: the link you received) into Downloads.
2. Right-click each zip → **Extract All...** → **Extract**. This gives the
   folders `gesla-dedup-main` and `gesla-dedup-review-data` in Downloads.
3. Open `gesla-dedup-main` (Windows often makes a second `gesla-dedup-main`
   folder inside it: open that one too) and double-click
   `run_review_app.bat`. If Windows shows "Windows protected your PC", click
   **More info → Run anyway**.

The launcher finds `gesla-dedup-review-data`, moves the data into place and
starts the app in the browser (<http://127.0.0.1:5051>). It uses Anaconda if
it has Flask and pandas; otherwise the first start creates a private Python
environment in `%LOCALAPPDATA%\gesla-dedup-venv` (one or two minutes, needs an
internet connection). If Python is not installed, install it from
<https://www.python.org/downloads/windows/> and tick **Add python.exe to PATH**.
Close the black window to stop the app; double-click the file again to restart.

## Using the app

- The group list shows every group with the decision, the automated result and
  the reviewer's note; use the search box (station, site or group number) and
  the filters.
- **Review →** opens a group: stations and their metadata, the decision per
  station, what the automated method did (with periods and level checks), the
  time series (zoom with the mouse; the black line is the merged record) and
  the map. Groups the reviewer corrected show a banner with the correction.
- The **Raw data** option needs the GESLA-4.1 station files and is not
  available with the review-data package; zooming works on the overview data.

The app saves any clicked decision into the local copy
(`review_app/data/review_v2.csv`) only; it never changes the shared data.
Notes or questions about a group are best sent with the group number.

## For the repository owner: making the package

On the computer with all the data:

```text
cd review_app
python prepare_review_package.py
```

It writes `export/gesla-dedup-review-data.zip` in the data folder (about 200
MB). Share it with a OneDrive or Google Drive link. Rebuild it after re-running
the pipeline, so it shows the current results.
