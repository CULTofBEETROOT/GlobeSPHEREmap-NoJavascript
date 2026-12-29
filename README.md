# GlobeSPHEREmap-NoJavascript
A simple yet heavy, rotating, GLOBE Spherical MAP to fly around without javascript 

PREREQUISITs:
+ You should have 16GB ram to be comfortable,
+ A local screen / laptop, 
+ the package pyshp must be installed : apt install python3-pyshp
+ the file https://www.geonames.org/ (Free · Creative Commons Attribution 4.0) : https://download.geonames.org/export/dump/cities500.zip
+ you should create the brother input file events.csv at project root-directory (an example is in this repo)
+ you should have python3 installed


in short : 
```
sudo apt install python3 python3-pyshp \
wget -P Downloads/ 'https://download.geonames.org/export/dump/cities500.zip' \
python3 makeGLOBE-v10.py \
firefox page10.html
```
and wait, wait, wait, wait, wait and then click the page10.html and wait wait wait wait wait 
and be dull!
