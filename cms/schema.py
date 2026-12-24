from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

Route = Annotated[str, Field(max_length=256, pattern=r"^/(?:[a-z0-9][a-z0-9-]*/)*$")]
Image = Annotated[str, Field(pattern=r"^(?:/media/[a-f0-9]{64}\.webp)?$")]
Code = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{0,128}$")]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=10000, str_strip_whitespace=True)


class Brand(Model):
    name: str = Field(default="", max_length=120)
    subtitle: str = ""
    logo: Image = ""
    favicon: Image = ""
    theme: Literal["paper", "sage", "night"] = "paper"
    accent: str = Field(default="#853551", pattern=r"^#[0-9A-Fa-f]{6}$")
    fonts: Literal["serif", "sans"] = "serif"
    footer: str = ""


class Link(Model):
    label: str = Field(min_length=1, max_length=90)
    path: Route


class Navigation(Model):
    menu: list[Link] = Field(
        default=[Link(label="Главная", path="/"), Link(label="Контакты", path="/contacts/")],
        max_length=50,
    )
    footer: list[Link] = Field(default=[Link(label="Политика", path="/privacy/")], max_length=50)
    layout: Literal["page", "hero"] = "page"
    hero: str = ""


class Contacts(Model):
    phone: str = ""
    telegram: str = ""
    whatsapp: str = ""
    email: str = ""
    city: str = ""
    booking: str = ""
    form: bool = False

    @model_validator(mode="after")
    def validate_urls(self):
        for value in (self.telegram, self.whatsapp, self.booking):
            if value and (not value.startswith("https://") or not urlsplit(value).hostname):
                raise ValueError("HTTPS required")
        return self


class SEO(Model):
    indexing: StrictBool = False
    title: str = "{title} · {name}"
    og: Image = ""
    yandex: Code = ""
    google: Code = ""
    metrika: str = Field(default="", pattern=r"^[0-9]{0,14}$")
    redirects: dict[Route, Route] = Field(default={}, max_length=5000)


class Modules(Model):
    blog: bool = False
    services: bool = False
    events: bool = False
    tests: bool = False
    shop: bool = False


class Legal(Model):
    privacy: str = ""
    offer: str = ""
    details: str = ""
    disclaimer: str = ""
    modules: Modules = Modules()


class Settings(Model):
    brand: Brand = Brand()
    navigation: Navigation = Navigation()
    contacts: Contacts = Contacts()
    seo: SEO = SEO()
    legal: Legal = Legal()
    revision: int = 0


class Meta(Model):
    noindex: StrictBool = False
    description: str = ""


class Page(Model):
    path: Route
    title: str = Field(min_length=1, max_length=300)
    body: str = Field(max_length=500000)
    publish: StrictBool = False
    meta: Meta = Meta()
    version: int = 0


class External(Page):
    external_id: str = Field(min_length=1, max_length=200)


def reserved(path):
    return path.split("/")[1] in {
        "my-account",
        "admin",
        "api",
        "media",
        "static",
        "health",
        "search",
        "forms",
    }


def active(path, settings):
    return settings.legal.modules.model_dump().get(path.split("/")[1], True)
