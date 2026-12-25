# Nicole and Noelle

Two voice assistants for Windows that play music on Spotify and YouTube Music, and answer questions. Speech and answers are worked out on
your own PC. They share the same code.

- **Nicole**: calm and precise, and appears through green blocks. Say "Nicole, play ...".
- **Noelle**: a shy reindeer who loves Christmas. Say "Noelle, play ...".

## Install

You need Windows 10 or 11, a microphone, about 9 GB of free space and Spotify Premium. An NVIDIA graphics card makes them faster.

1. Click **Code**, then **Download ZIP**. Right-click the zip and choose **Extract All**.
2. Double-click **Install Nicole** or **Install Noelle**. If Windows warns you, click **More info**, then **Run anyway**.
3. You need a free Spotify Client ID: make an app at https://developer.spotify.com/dashboard, set its Redirect URI to exactly
   `http://127.0.0.1:8765/callback` and tick **Web API**.

They start with Windows, and update themselves from here. To turn that off, set `UPDATE = False` at the top of `online.py`.
What they can do is in [nicole/README.md](nicole/README.md) and [noelle/README.md](noelle/README.md).

## Making changes

`nicole` and `noelle` are built by `installer/pack.py` from Nicole's own folder. Noelle's differences are in `installer/noelle` and `pack.py`.

## Credits

A fan project, not connected to Sega, Nintendo, Spotify, Google or anyone else. The characters, pictures and sounds belong to their owners.
This work includes material from the System Reference Document 5.2.1 ("SRD 5.2.1") by Wizards of the Coast LLC, available at
https://www.dndbeyond.com/srd, licensed under the
[Creative Commons Attribution 4.0 International License](https://creativecommons.org/licenses/by/4.0/legalcode).
