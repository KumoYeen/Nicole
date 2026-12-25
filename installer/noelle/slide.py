    def _draw_sweep(self, canvas, bar, now):
        """Slide and fade from the old look to the new one."""
        part = min(max((now - self.sweep.began) / self.sweep.length, 0), 1)
        ease = 1 - (1 - part) ** 3
        old, new = self.old, self.look
        widths = (old or new).width, (new or old).width
        if not old:  # she arrives as a bubble that opens
            widths = self.h, new.width
        elif not new:
            widths = old.width, self.h
        width = round(widths[0] + (widths[1] - widths[0]) * ease)
        fade = ease if not old else 1 - part ** 2 if not new else min(part / 0.5, 1)
        picture = self._at_width(new or old, width, now)
        if old and new:
            if fade < 1:
                picture = picture * fade + self._at_width(old, width, now) * (1 - fade)
        else:  # it comes down from above, and goes back up
            up = round((1 - fade) * self.pad * 0.8)
            picture[:picture.shape[0] - up] = picture[up:].copy()
            picture *= fade
        bar[:] = picture

    def _at_width(self, look, width, now):
        """A look, drawn at another width."""
        if width != look.width:
            resized = self._make_look(width, look.text, look.icon, look.face, look.busy)
            resized.scroll, resized.ticker = look.scroll, look.ticker
            resized.wave = look.wave if width > self._px(150) else None  # it needs some room
            look = resized
        return self._compose(look, self.behind_now, now)

