# AltServer-Linux-PyScript

## About the script 

It's a script to make the operation of AltServer-Linux easier so you could sideload with Linux easyily

# Features

- [x] WiFi Refreshing
- [x] WiFi Installation
- [x] Tethered Refreshing
- [x] Tethered Installation
- [x] Install your own iPA file by entering the absolute path
- [x] Script Updating
- [x] Independently Resource Updating

# Getting start

`apt setup dependencies`
```
sudo apt-get install usbmuxd libimobiledevice6 libimobiledevice-utils
```
```
sudo apt-get install wget curl libavahi-compat-libdnssd-dev
```

`Fedora setup dependencies`
```
sudo dnf install python3-requests usbmuxd libimobiledevice-utils avahi-compat-libdns_sd-devel
```

`libimobiledevice-utils` provides `idevice_id`, `ideviceinfo`, and `idevicepair`.
The Avahi development package provides the unversioned `libdns_sd.so` loaded by
AltServer. Connect and unlock your device, accept the Trust prompt, and run
`idevicepair pair` if pairing is needed.

These packages address local dependencies; Apple account authentication and the
Anisette server have separate compatibility requirements.

# Usage

`curl https://raw.githubusercontent.com/powenn/AltServer-Linux-PyScript/rewrite/main.py > main.py`

`python3 main.py`

**Known issues**

- The script downloads AltServer-Linux v0.0.5, which is built on AltServer-Windows 1.5.0 (2022). On iOS 26.4 and later, apps it signs (including AltStore) crash on launch: upstream fixed this in AltServer 1.7.4 by updating ldid, and AltServer-Linux has not been rebuilt. The script warns before installing on those versions. To test another build, put it at `resource/AltServer`.
- On iOS 18 and later with a free Apple ID, AltServer-Linux v0.0.5 removes other free provisioning profiles while installing, which can leave other sideloaded apps unverified (fixed upstream in AltServer 1.7.2).
- AltServer keeps its signing certificate in `AltServerData` next to `main.py`. Keep that folder: without it AltServer revokes the existing certificate, and apps signed with it stop launching.
- Output of AltServer, anisette-server and netmuxd goes to the `logs` folder.
- If you run a fork, set `SCRIPT_REPO` at the top of `main.py` to it, or the `u` option replaces your `main.py` with this repository's.

To see why an app closes on launch, run `idevicesyslog | grep -iE "altstore|amfi|codesign|signature"` while you open it, or copy the crash reports with `idevicecrashreport -k -e ./crashes` and open the `AltStore-*` one (add `-n` to either over Wi-Fi). A `CODESIGNING` termination or an AMFI message about the signature means the signature was rejected.

**If WiFi refreshing is not working**

Check the two services, if they aren't up and running, then these commands down below will start them

`avahi-daemon.service` and `avahi-daemon.socket`

**Check the status**

`systemctl status avahi-daemon.service`

`systemctl status avahi-daemon.socket`

**Start**

`systemctl start avahi-daemon.service`

`systemctl start avahi-daemon.socket`

**To run automatically on boot use the *enable* command**

`systemctl enable avahi-daemon.service`

`systemctl enable avahi-daemon.socket`

# Want to use it as an app?

![Screenshot](https://github.com/powenn/AltServer-Linux-PyScript/blob/rewrite/Images/01.png)

`curl https://raw.githubusercontent.com/powenn/AltServer-Linux-PyScript/rewrite/AltServer.desktop > AltServer.desktop`

You might want to give it an app icon  
I am using `https://altstore.io/images/AltStore_AppIcon-p-500.png` as app icon  
download the image and edit the desktop file

set  
`Icon=THE_ABSOLUTE_PATH_OF_THE_IMAGE`  
set  
`Path=THE_DIR_WHICH_CONTAINS_THE_PYTHON_SCRIPT`  
then  
`sudo cp 'THE_DESKTOP_ENTRY_FILE' '/usr/share/applications/AltServer.desktop'`

[Demo video](https://github.com/powenn/AltServer-Linux-PyScript/discussions/7)

# Credits

[NyaMisty](https://github.com/NyaMisty) for [AltServer-Linux](https://github.com/NyaMisty/AltServer-Linux)

[jkcoxson](https://github.com/jkcoxson) for [netmuxd](https://github.com/jkcoxson/netmuxd)

[Dadoum](https://github.com/Dadoum) for [Provision](https://github.com/Dadoum/Provision)

[Macley](https://github.com/Macleykun) for testing and figure out avahi-daemon issue
