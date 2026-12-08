"""Legend-style editor (fix 6.8.2 items 3-5, reports 2017 / 1835 / 1351): one dialog for every legend type - scale bar,
colour bar / swatch legend (KAM, GROD, GOS, GND, CI, IQ, fit; phase, ID and boundary legends) and IPF key. Edits the
legend's LegendStyle (font, size in pt, orientation, title, ticks, number format, box, padding) and, for the scale bar
'MTEX with axes', which map axes get an arrow. 'Save as default' stores the look as the Settings default of the kind
(new legends start from it)."""
from __future__ import annotations

from typing import Callable

from nicegui import ui

from ..legends import AUTO_W, MTEX_COLORBAR, NUMBER_FORMATS, available_fonts, default_look
from ..settings import LegendStyle, load_settings, save_preferences

KIND_NAMES = {"scale_bar": "scale bar", "colorbar": "colour bar / legend", "ipf_key": "IPF key"}


def save_default(kind: str, look: LegendStyle, axes: list[str] | None = None) -> None:
    s = load_settings()
    styles = dict(s.figure.legend_styles or {})
    styles[kind] = look
    s.figure.legend_styles = styles
    if kind == "scale_bar" and axes is not None:
        s.figure.scale_bar_axes = list(axes)
    save_preferences(s)


def legend_style_dialog(kind: str, look: dict | None, on_change: Callable[[dict, list[str] | None], None],
                        axes: list[str] | None = None, axis_labels: list[str] | None = None,
                        scale_bar_style: str | None = None, auto_title: str = "",
                        size: dict | None = None, on_size: Callable[[float | None, bool], None] | None = None,
                        extra: Callable[[], None] | None = None) -> ui.dialog:
    """Open the editor for one legend. on_change(look dict, axes_shown or None) is called on every change (the map
    redraws at once, the view state is saved). auto_title: the automatic title (colour bar: quantity and unit),
    shown in the title field and editable; size {w: fraction of the map width, auto} with on_size(w or None, auto):
    the legend's size (fix 6.8.8 item 10); extra(): builds kind-specific fields (scale bar style and length)."""
    lk = LegendStyle.model_validate(look) if look else default_look(kind)
    ax = list(axes) if axes is not None else list(load_settings().figure.scale_bar_axes)
    labels = (list(axis_labels or []) + ["x", "y", "z"])[:3]
    fonts = {"": "default (" + ("Times New Roman" if kind == "scale_bar" and scale_bar_style != "app" else "Arial")
             + ")", **{f: f for f in available_fonts()}}
    # on the page itself, not inside the Style menu that opened it: refreshing the menu must not delete the dialog
    with ui.context.client.layout:
        dlg = ui.dialog().mark("legend_style_dialog")
    dlg.on("hide", lambda _e: dlg.delete())
    w: dict = {}

    def cur() -> LegendStyle:
        def f(name, default=None):
            v = w[name].value if name in w else default
            return default if v in (None, "") and default is not None else v
        tt = (w["title_text"].value or "").strip()
        return LegendStyle(
            font=w["font"].value or "", font_pt=float(f("font_pt", 8.0)), bold=None if w["bold"].value == "" else
            w["bold"].value == "bold", orientation=w["orientation"].value, title=bool(w["title"].value),
            title_text="" if tt == auto_title.strip() else tt, title_pos=w["title_pos"].value, ticks=int(f("ticks", 2)),
            number_format=w["number_format"].value or "", box=bool(w["box"].value),
            box_color=(w["box_color"].value or "") if w["box_custom"].value else "",
            box_opacity=None if w["op_default"].value else float(w["box_opacity"].value),
            padding_pt=None if w["pad_default"].value else float(f("padding_pt", 2.7)))

    def axes_now() -> list[str] | None:
        if kind != "scale_bar":
            return None
        return [a for a in ("x", "y", "z") if w[f"ax_{a}"].value]

    def changed(_=None) -> None:
        try:
            lk_ = cur()
        except Exception:  # noqa: BLE001  (a field half typed)
            return
        w["box_opacity"].set_enabled(not w["op_default"].value)
        w["padding_pt"].set_enabled(not w["pad_default"].value)
        w["box_color"].set_visibility(bool(w["box_custom"].value))
        on_change(lk_.model_dump(mode="json"), axes_now())

    with dlg, ui.card().classes("w-[30rem] gap-2").mark("legend_style_card"):
        ui.label(f"Legend style: {KIND_NAMES.get(kind, kind)}").classes("text-lg font-semibold")
        ui.label("Sizes in points of the printed figure (the whole map at Settings > Figure style > figure width; "
                 "exports in 'width' mode: the export width). Text, arrows, bar thickness and padding follow the font "
                 "size; the box fits its content.").classes("text-xs ti-muted")
        if size is not None and on_size is not None:
            # size of the legend on the map (all legends, fix 6.8.8 item 10, report 1818)
            with ui.row().classes("w-full no-wrap gap-2 items-end").mark("ls_size_row"):
                sz = ui.number("size [% of the map width]", value=round(100 * float(size.get("w") or
                                                                                  AUTO_W.get(kind, 0.2)), 1),
                               min=3, max=100, step=1).classes("grow").props("dense debounce=400").mark("ls_size")
                sz_auto = ui.checkbox("auto size", value=bool(size.get("auto"))).props("dense").mark("ls_size_auto")
                sz.set_enabled(not sz_auto.value)

                def size_changed(_=None) -> None:
                    sz.set_enabled(not sz_auto.value)
                    if sz_auto.value:
                        on_size(None, True)
                    elif sz.value:
                        on_size(max(0.03, min(1.0, float(sz.value) / 100)), False)
                sz.on_value_change(size_changed)
                sz_auto.on_value_change(size_changed)
        if extra is not None:
            extra()
        if kind == "colorbar":
            def mtex_preset() -> None:
                w["box"].value = True
                w["box_custom"].value = True
                w["box_color"].value = MTEX_COLORBAR["box_color"]
                w["op_default"].value = False
                w["box_opacity"].value = MTEX_COLORBAR["box_opacity"]
                changed()
            ui.button("MTEX look (semi-transparent black box, white text)", icon="contrast", on_click=mtex_preset) \
                .props("outline dense no-caps").mark("ls_mtex_preset")
        with ui.row().classes("w-full no-wrap gap-2 items-end"):
            w["font"] = ui.select(fonts, value=lk.font if lk.font in fonts else "", label="font", with_input=True) \
                .classes("grow").props('dense options-dense virtual-scroll-slice-size=40 '
                                       'popup-content-style="max-height: 320px"').mark("ls_font") \
                .tooltip("All fonts installed on this PC; type to search")
            w["font_pt"] = ui.number("font size [pt]", value=lk.font_pt, min=3, max=72, step=0.5) \
                .classes("w-28").props("dense").mark("ls_font_pt")
            w["bold"] = ui.select({"": "default", "bold": "bold", "regular": "regular"},
                                  value="" if lk.bold is None else ("bold" if lk.bold else "regular"),
                                  label="weight").classes("w-28").props("dense").mark("ls_bold")
        with ui.row().classes("w-full no-wrap gap-2 items-end"):
            w["orientation"] = ui.select(
                {"horizontal": "horizontal", "vertical": "vertical"}, value=lk.orientation,
                label="orientation").classes("w-36").props("dense").mark("ls_orientation").tooltip(
                "Colour bar: bar direction. Swatches: one column (vertical) or rows of four (horizontal). IPF keys: "
                "side by side or stacked. Scale bar with axes: arrows above the bar (vertical, as MTEX) or left of it.")
            w["title"] = ui.checkbox("title", value=lk.title).props("dense").mark("ls_title").tooltip(
                "Scale bar: the length label ('50 µm'); colour bar: its quantity; swatches and IPF key: the text below")
            w["title_pos"] = ui.select({"top": "top", "bottom": "bottom"}, value=lk.title_pos,
                                       label="title position").classes("w-32").props("dense").mark("ls_title_pos")
        w["title_text"] = ui.input("title" + (f" (default: {auto_title})" if auto_title else " text"),
                                   value=lk.title_text or auto_title).classes("w-full") \
            .props("dense clearable").mark("ls_title_text") \
            .tooltip("Edit the title; the default is the quantity and its unit. Empty or the default = follows the "
                     "map kind")
        with ui.row().classes("w-full no-wrap gap-2 items-end"):
            w["ticks"] = ui.number("tick labels", value=lk.ticks, min=2, max=11, step=1).classes("w-28") \
                .props("dense").mark("ls_ticks").tooltip("Colour bars: number of values written (2 = both ends)")
            w["number_format"] = ui.select(NUMBER_FORMATS, value=lk.number_format if lk.number_format in NUMBER_FORMATS
                                           else "", label="number format").classes("grow").props("dense") \
                .mark("ls_number_format")
        with ui.row().classes("w-full no-wrap gap-2 items-center"):
            w["box"] = ui.checkbox("box", value=lk.box).props("dense").mark("ls_box")
            w["box_custom"] = ui.checkbox("own colour", value=bool(lk.box_color)).props("dense").mark("ls_box_custom")
            w["box_color"] = ui.color_input("box colour", value=lk.box_color or "#ffffff", preview=True) \
                .classes("w-36").props("dense").mark("ls_box_color")
        with ui.row().classes("w-full no-wrap gap-2 items-center"):
            w["op_default"] = ui.checkbox("default opacity", value=lk.box_opacity is None).props("dense") \
                .mark("ls_op_default")
            w["box_opacity"] = ui.slider(min=0, max=1, step=0.05, value=lk.box_opacity if lk.box_opacity is not None
                                         else 0.6).props("dense label").classes("grow").mark("ls_box_opacity")
        with ui.row().classes("w-full no-wrap gap-2 items-center"):
            w["pad_default"] = ui.checkbox("default padding (font / 3)", value=lk.padding_pt is None).props("dense") \
                .mark("ls_pad_default")
            w["padding_pt"] = ui.number("padding [pt]", value=lk.padding_pt if lk.padding_pt is not None
                                        else round(lk.font_pt / 3, 1), min=0, max=40, step=0.5).classes("w-32") \
                .props("dense").mark("ls_padding")
        if kind == "scale_bar":
            ui.label("Scale bar 'MTEX with axes': arrows shown").classes("text-sm mt-1")
            with ui.row().classes("gap-3").mark("ls_axes"):
                for a, lab in zip(("x", "y", "z"), labels):
                    w[f"ax_{a}"] = ui.checkbox(f"{lab} ({a}{', into / out of the page' if a == 'z' else ''})",
                                               value=a in ax).props("dense").mark(f"ls_ax_{a}")
        for x in w.values():
            x.on_value_change(changed)
        w["box_opacity"].set_enabled(not w["op_default"].value)
        w["padding_pt"].set_enabled(not w["pad_default"].value)
        w["box_color"].set_visibility(bool(w["box_custom"].value))

        def save_def() -> None:
            try:
                save_default(kind, cur(), axes_now())
            except Exception as e:  # noqa: BLE001
                ui.notify(f"Could not save the default: {e}", type="negative")
                return
            ui.notify(f"Saved as the default {KIND_NAMES.get(kind, kind)} style: new legends start from it "
                      "(Settings > Figure style).", type="positive")

        def reset() -> None:
            d = default_look(kind)
            on_change(d.model_dump(mode="json"), axes_now())
            dlg.close()
            ui.notify("The legend uses the default style again. Reopen 'Style…' to edit it.", type="info")
        with ui.row().classes("w-full justify-end gap-2 mt-2"):
            ui.button("Reset to default", on_click=reset).props("flat").mark("ls_reset")
            ui.button("Save as default", icon="bookmark", on_click=save_def).props("outline").mark("ls_save_default")
            ui.button("Close", on_click=dlg.close).mark("ls_close")
    dlg.open()
    return dlg
