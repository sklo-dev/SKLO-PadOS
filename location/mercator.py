# SPDX-License-Identifier: GPL-2.0-or-later
"""Web Mercator, coordinates in logical 256-pixel map tiles."""
import math

LIMIT = 85.0511287798066
TILE = 256
EARTH = 40075016.68557849


def coordinates(lat, lon):
    if (type(lat) not in (int, float) or type(lon) not in (int, float)
            or not -90 <= lat <= 90 or not -180 <= lon <= 180):
        raise ValueError("coordinates")
    return float(lat), float(lon)


def world(lat, lon, z):
    lat, lon = coordinates(lat, lon)
    n = TILE * 2**z
    lat = math.radians(max(-LIMIT, min(LIMIT, lat)))
    return (lon+180)/360*n % n, max(0, min(n, (1-math.asinh(math.tan(lat))/math.pi)/2*n))


def geographic(x, y, z):
    n = TILE * 2**z
    return (math.degrees(math.atan(math.sinh(math.pi*(1-2*max(0,min(n,y))/n)))),
            x % n / n * 360 - 180)


def tiles(lat, lon, z, width, height):
    """Visible tiles plus one ring. Unwrapped display x, canonical request x."""
    x,y = world(lat,lon,z)
    left,top = x-width/2,y-height/2
    n=2**z
    result=[]
    for row in range(max(0,math.floor(top/TILE)-1),min(n,math.ceil((top+height)/TILE)+1)):
        for col in range(math.floor(left/TILE)-1,math.ceil((left+width)/TILE)+1):
            result.append(dict(key=(z,col%n,row), x=col*TILE-left,y=row*TILE-top))
    return sorted(result,key=lambda t:(t["x"]+128-width/2)**2+(t["y"]+128-height/2)**2)


def accuracy(lat,z):
    return min(100000,max(5,math.ceil(8*EARTH*math.cos(math.radians(lat))/(TILE*2**z))))
