# SPDX-License-Identifier: GPL-2.0-or-later
"""Stable delegates and viewport-bounded, GUI-thread-only PNG decoding."""
import hashlib
from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt
from PySide6.QtGui import QImage
from PySide6.QtQuick import QQuickImageProvider


class TileImages(QQuickImageProvider):
    def __init__(self):
        super().__init__(QQuickImageProvider.Image)
        self.images={}
        self.decodes=0

    def retain(self,keys):
        self.images={k:v for k,v in self.images.items() if k in keys}

    def publish(self,key,data):
        digest=hashlib.sha256(data).hexdigest()
        previous=self.images.get(key)
        if previous is None or previous[0]!=digest:
            image=QImage.fromData(data,"PNG")
            if image.isNull() or image.size().width()!=256 or image.size().height()!=256:
                return ""
            self.decodes+=1
            self.images[key]=(digest,image)
        return "image://tiles/"+"/".join(map(str,key))+"?"+digest

    def requestImage(self,identifier,size,requestedSize):
        key=tuple(map(int,identifier.split("?")[0].split("/")))
        entry=self.images.get(key)
        image=entry[1] if entry else QImage()
        size.setWidth(image.width())
        size.setHeight(image.height())
        return image


class TileModel(QAbstractListModel):
    ROLES={Qt.UserRole+1:b"tileX",Qt.UserRole+2:b"tileY",Qt.UserRole+3:b"tileSource"}
    FIELDS=("x","y","source")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows=[]

    def roleNames(self):
        return self.ROLES

    def rowCount(self,parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self,index,role):
        if index.isValid() and role in self.ROLES:
            return self.rows[index.row()][self.FIELDS[role-Qt.UserRole-1]]
        return None

    def update(self,rows):
        wanted={row["key"]:row for row in rows}
        for i in range(len(self.rows)-1,-1,-1):
            if self.rows[i]["key"] not in wanted:
                self.beginRemoveRows(QModelIndex(),i,i)
                self.rows.pop(i)
                self.endRemoveRows()
        for i,old in enumerate(self.rows):
            new=wanted.pop(old["key"])
            roles=[role for role,field in zip(self.ROLES,self.FIELDS) if old[field]!=new[field]]
            self.rows[i]=new
            if roles:
                self.dataChanged.emit(self.index(i),self.index(i),roles)
        if wanted:
            self.beginInsertRows(QModelIndex(),len(self.rows),len(self.rows)+len(wanted)-1)
            self.rows.extend(wanted.values())
            self.endInsertRows()
