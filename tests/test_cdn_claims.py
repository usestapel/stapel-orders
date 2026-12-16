"""Cart and order line images are claimed, so the CDN sweep never reaps them.

A line snapshots the resolver's image; when the source is a CDN ref
(``<kind>/<64 hex>``) the line now claims it by construction. Every test drives
the module's own path (HTTP, checkout, the cart purge, the user merge) against
the real CDN sweep a TTL plus an hour ahead (``stapel_cdn.testing.sweep_survival``).
Before 0.3.0 a line held the ref and nothing registered it: the picture of a
placed order dangled once the listing let go.
"""
import datetime
import uuid

import pytest
from django.db import transaction
from django.utils import timezone

from stapel_orders.models import Cart, CartLine, Order, OrderLine
from stapel_orders.services import cart as cart_service

from .test_checkout import CHECKOUT, LINES, add, body
from .test_merge import merged

pytestmark = pytest.mark.django_db

KIND = "listing"


def _holders(ref):
    from stapel_cdn.models import Image

    return Image.objects.get(file_hash=ref.split("/")[1]).refs


def _fake_ref(char="a"):
    return f"{KIND}/{char * 64}"


def test_the_claim_keys_are_frozen():
    """Hosts and the CDN rows hold claims under these keys."""
    from stapel_core.django.cdn.claims import claim_key, claim_refs

    ref = _fake_ref()
    cart_line = CartLine(pk=7, purchasable_type="item", purchasable_key="a", image=ref)
    order_line = OrderLine(pk=9, purchasable_type="item", purchasable_key="a", image=ref)
    assert claim_key(cart_line) == ("orders", "cart_line", "7")
    assert claim_key(order_line) == ("orders", "order_line", "9")
    assert claim_refs(cart_line) == {ref}
    assert claim_refs(order_line) == {ref}
    # a plain URL snapshot is not a CDN ref: nothing to claim
    assert claim_refs(CartLine(pk=1, image="https://cdn.example/a.jpg")) == frozenset()


def test_cart_line_image_survives_sweep(auth_client, user, catalog):
    from stapel_cdn.testing import sweep_survival

    with sweep_survival() as media:
        ref = media.upload_image(user, kind=KIND)
        catalog.put("a", image=ref)
        add(auth_client, "a")
        line = CartLine.objects.get()
        media.assert_survives(ref)
        assert _holders(ref) == [f"orders/cart_line/{line.pk}"]


def test_removing_a_cart_line_releases_its_image(auth_client, user, catalog):
    from stapel_cdn.testing import sweep_survival

    with sweep_survival() as media:
        gone, kept = media.upload_image(user, kind=KIND), media.upload_image(user, kind=KIND)
        catalog.put("a", image=gone)
        catalog.put("b", image=kept)
        add(auth_client, "a")
        add(auth_client, "b")
        media.assert_survives(gone)
        line = CartLine.objects.get(purchasable_key="a")
        assert auth_client.delete(f"{LINES}{line.pk}/").status_code == 200
        media.assert_reaped(gone)
        media.assert_survives(kept)

        assert auth_client.delete("/orders/api/v1/cart/").status_code == 200
        media.assert_reaped(kept)


def test_a_refreshed_snapshot_moves_the_claim(auth_client, user, catalog):
    from stapel_cdn.testing import sweep_survival

    with sweep_survival() as media:
        old = media.upload_image(user, kind=KIND)
        catalog.put("a", image=old)
        add(auth_client, "a")
        media.assert_survives(old)
        # the listing swaps its picture; adding the pair again re-reads the resolver
        new = media.upload_image(user, kind=KIND)
        catalog.put("a", image=new)
        add(auth_client, "a")
        assert CartLine.objects.get().image == new
        media.assert_reaped(old)
        media.assert_survives(new)


def test_the_cart_purge_releases_images(auth_client, user, catalog):
    from stapel_cdn.testing import sweep_survival

    with sweep_survival() as media:
        ref = media.upload_image(user, kind=KIND)
        catalog.put("a", image=ref)
        add(auth_client, "a")
        media.assert_survives(ref)
        Cart.objects.update(updated_at=timezone.now() - datetime.timedelta(days=400))
        assert cart_service.purge_carts() == 1
        media.assert_reaped(ref)


def test_the_user_merge_keeps_the_claim(guest, user, catalog):
    from stapel_cdn.testing import sweep_survival

    with sweep_survival() as media:
        ref = media.upload_image(user, kind=KIND)
        catalog.put("a", image=ref)
        cart_service.add_line(str(guest.pk), "item", "a", 1)
        line = CartLine.objects.get()
        merged(guest, user)
        assert CartLine.objects.get().cart.user_id == str(user.pk)
        media.assert_survives(ref)
        assert _holders(ref) == [f"orders/cart_line/{line.pk}"]


def test_order_line_image_survives_sweep(auth_client, user, catalog):
    """The order keeps what it shows: the line outlives the cart line, the listing and the TTL."""
    from stapel_cdn.testing import sweep_survival

    with sweep_survival() as media:
        ref = media.upload_image(user, kind=KIND)
        catalog.put("a", image=ref)
        add(auth_client, "a")
        resp = auth_client.post(CHECKOUT, body(uuid.uuid4()), format="json")
        assert resp.status_code == 201, resp.content
        order_line = Order.objects.get().lines.get()
        assert order_line.image == ref
        assert not CartLine.objects.exists()
        media.assert_survives(ref)
        assert _holders(ref) == [f"orders/order_line/{order_line.pk}"]

        # the order is gone: its lines release
        Order.objects.all().delete()
        media.assert_reaped(ref)


def test_a_bare_update_of_an_image_is_refused(auth_client, user, catalog):
    from stapel_core.django.cdn.claims import UntrackedCdnRefWrite

    catalog.put("a")
    add(auth_client, "a")
    with pytest.raises(UntrackedCdnRefWrite), transaction.atomic():
        CartLine.objects.update(image=_fake_ref("b"))
    assert CartLine.objects.get().image == "https://cdn.example/a.jpg"


def test_the_migration_changes_no_column():
    """0005 only re-types the two image columns as ref fields; the DB type is the same."""
    from importlib import import_module

    ops = import_module("stapel_orders.migrations.0005_cdn_ref_fields").Migration.operations
    assert [(type(o).__name__, o.model_name, o.name) for o in ops] == [
        ("AlterField", "cartline", "image"),
        ("AlterField", "orderline", "image"),
    ]
