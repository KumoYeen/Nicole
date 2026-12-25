"""The small YouTube Music window. It runs as its own program; youtube.py sends it a line for each request and reads a line back."""
import json
import os
import sys
import threading
import time

os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = "--autoplay-policy=no-user-gesture-required"
import webview

HOME = "https://music.youtube.com/"
# Without this, the site can stop the next song with a "Leave this page?" question.
STAY_QUIET = "window.addEventListener('beforeunload', e => e.stopImmediatePropagation(), true); true"
STATE = """(() => { const p = document.getElementById('movie_player');
  if (!p || !p.getPlayerState) return {ready: false, address: location.href};
  const v = document.querySelector('video'), d = p.getVideoData() || {}, m = navigator.mediaSession.metadata, 
    same = m && m.title === d.title,  // during an advert, the page describes the advert instead
    art = same && m.artwork && m.artwork.length ? m.artwork[0].src : '';
  return {ready: true, advert: p.classList.contains('ad-showing'), playing: !!v && !v.paused, id: d.video_id || '', title: d.title || '', artist: (same && m.artist) || d.author || '', art, volume: p.getVolume(), address: location.href}; })()"""
# The page's own way of asking YouTube Music for something, so signing in stays between the two of them.
LIKED = """(() => {
  if (typeof ytcfg === 'undefined' || !document.querySelector('ytmusic-app')?.networkManager) return {};
  if (!ytcfg.get('LOGGED_IN')) return {signed_in: false};
  if (!window.nicoleLiked) {
    const answer = window.nicoleLiked = {signed_in: true}, ask = body => document.querySelector('ytmusic-app').networkManager.fetch('/browse', body);
    const find = (o, key, all = []) => {
      if (o && typeof o === 'object') for (const k in o) k === key ? all.push(o[k]) : find(o[k], key, all);
      return all;
    };
    (async () => {
      const songs = [];
      let page = await ask({browseId: 'VLLM'});
      for (let i = 0; page && i < 60; i++) {
        for (const row of find(page, 'musicResponsiveListItemRenderer')) {
          const texts = (row.flexColumns || []).map(c => c.musicResponsiveListItemFlexColumnRenderer?.text?.runs || []);
          const id = row.playlistItemData?.videoId, by = (texts[1] || []).filter(r => r.navigationEndpoint?.browseEndpoint);
          if (!id || !texts[0]?.length) continue;
          songs.push({videoId: id, title: texts[0].map(r => r.text).join(''), artists: (by.length ? by : (texts[1] || []).slice(0, 1)).map(r => ({name: r.text})),
            resultType: JSON.stringify(by).includes('PAGE_TYPE_USER_CHANNEL') ? 'video' : 'song', album: {name: (texts[2] || []).map(r => r.text).join('')},
            thumbnails: (find(row.thumbnail, 'thumbnails')[0] || []).slice(-1)});
        }
        const more = find(page, 'continuationCommand')[0]?.token;
        page = more ? await ask({continuation: more}) : null;
      }
      answer.songs = songs;
    })().catch(error => { answer.error = String(error); });
  }
  const now = window.nicoleLiked;
  if (now.songs || now.error) window.nicoleLiked = null;  // look again next time
  return now;
})()"""
LIKE = """(() => { const b = document.querySelector('ytmusic-player-bar ytmusic-like-button-renderer');
  if (typeof ytcfg === 'undefined' || !b) return {};
  if (!ytcfg.get('LOGGED_IN')) return {signed_in: false};
  if (b.getAttribute('like-status') !== 'LIKE' && !CHECK) b.updateLikeStatus('LIKE');
  return {signed_in: true, liked: b.getAttribute('like-status') === 'LIKE'}; })()"""
DO = {"pause": "p.pauseVideo()", "resume": "p.playVideo()", "next": "p.nextVideo()", "previous": "p.previousVideo()"}


def handle(window, ask):
    if "open" in ask:
        window.evaluate_js(f"(() => {{ const p = document.getElementById('movie_player'); if (p && p.pauseVideo) p.pauseVideo(); }})(); {STAY_QUIET}")
        window.load_url(HOME + ask["open"])
        return True
    if "do" in ask:
        code = DO.get(ask["do"]) or f"p.setVolume({int(ask['volume'])})"
        return window.evaluate_js(f"(() => {{ const p = document.getElementById('movie_player'); if (!p || !p.playVideo) return false; {code}; return true; }})()")
    if "liked" in ask:
        return window.evaluate_js(LIKED)
    if "like" in ask:
        return window.evaluate_js(LIKE.replace("CHECK", "true" if ask["like"] == "check" else "false"))
    if "show" in ask:
        window.restore()
        return True
    return window.evaluate_js(STATE)


def listen(window):
    for line in sys.stdin:
        try:
            result = handle(window, json.loads(line))
        except Exception as error:  # the page may be between two songs
            result = {"error": f"{type(error).__name__}: {error}"}
        print(json.dumps(result), flush=True)
    window.destroy()  # Nicole has quit


if __name__ == "__main__":
    first = json.loads(sys.stdin.readline())
    window = webview.create_window("YouTube Music", HOME + first["open"], width=1000, height=680, minimized="show" not in first, background_color="#030303")
    print("true", flush=True)
    webview.start(lambda: threading.Thread(target=listen, args=(window,), daemon=True).start(), gui="edgechromium",
                  private_mode=False, storage_path=sys.argv[1])
