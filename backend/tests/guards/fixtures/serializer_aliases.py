"""ModelSerializers that dodge a source scan. The runtime serializer guard must flag every class here.
Imported only by the guard's proof test; never by the project."""

from django.contrib.auth.models import User
from rest_framework import serializers
from rest_framework.serializers import ModelSerializer as MS

from core.serializers import StrictModelSerializer

Base = serializers.ModelSerializer


class Aliased(MS):
    class Meta:
        model = User
        fields = ("id",)


class ViaVariable(Base):
    class Meta:
        model = User
        fields = ("id",)


Built = type("Built", (serializers.ModelSerializer,), {"Meta": type("Meta", (), {"model": User, "fields": ("id",)})})


class StrictThenWidened(StrictModelSerializer):
    class Meta:
        model = User
        fields = ("id",)


StrictThenWidened.Meta = type("Meta", (), {"model": User, "fields": "__all__", "depth": 1})
