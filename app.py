import customtkinter as ctk
from tkinter import filedialog
import yt_dlp, httpx, os, json, tempfile, re, threading, math, winsound

CONFIG_FILE = os.path.join(os.path.expanduser("~"), ".volkstimme_config.json")
VERSION = "1.0.0"
GITHUB_REPO = "raulpascolato/volkstimme"
GITHUB_API  = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"

def check_for_update(on_update_available):
    """Check GitHub for newer version — runs in background thread"""
    def worker():
        try:
            with httpx.Client(timeout=8) as c:
                r = c.get(GITHUB_API, headers={"Accept":"application/vnd.github+json"})
            if r.status_code != 200: return
            data = r.json()
            latest = data.get("tag_name","").lstrip("v")
            if not latest: return
            # Compare versions
            def ver(s):
                try: return tuple(int(x) for x in s.split("."))
                except: return (0,)
            if ver(latest) > ver(VERSION):
                # Find .exe asset
                assets = data.get("assets",[])
                exe_url = next((a["browser_download_url"] for a in assets
                    if a["name"].endswith(".exe")), None)
                if exe_url:
                    on_update_available(latest, exe_url)
        except: pass
    threading.Thread(target=worker, daemon=True).start()

def do_update(exe_url, on_progress):
    """Download new .exe and replace current one"""
    import urllib.request, sys, subprocess
    def worker():
        try:
            current_exe = sys.executable if getattr(sys,'frozen',False) else None
            if not current_exe:
                on_progress("error", "Only works in .exe mode")
                return
            tmp = current_exe + ".new.exe"
            on_progress("downloading", "")
            urllib.request.urlretrieve(exe_url, tmp)
            on_progress("installing", "")
            # Batch script: wait for app to close, replace, restart
            bat = current_exe + "_update.bat"
            with open(bat,"w") as f:
                f.write(f'''@echo off
timeout /t 2 /nobreak >nul
move /y "{tmp}" "{current_exe}"
start "" "{current_exe}"
del "%~f0"
''')
            subprocess.Popen(["cmd","/c",bat], creationflags=0x08000000)
            on_progress("done","")
        except Exception as e:
            on_progress("error", str(e))
    threading.Thread(target=worker, daemon=True).start()
MINIMAX_VOICE = "germany_recap_voice"
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

BG    = "#060608"; SURFACE = "#0d0d14"; CARD = "#111119"; CARD2 = "#17171f"; CARD3 = "#1d1d27"
ACC   = "#7c6af7"; ACC_H  = "#9585f9"; PINK = "#e0457b"; PINK_H = "#e85c8a"
GREEN = "#2dd4a0"; YELLOW = "#f5a623"; RED  = "#e05555"
TEXT  = "#dcdcf0"; MUTED  = "#52526a"; WHITE= "#ffffff"
DBTN  = "#1c1c2a"; DBTN_H = "#252538"
LANGUAGES = {"German":"🇩🇪","French":"🇫🇷","English":"🇬🇧","Spanish":"🇪🇸"}



def load_config():
    try:
        with open(CONFIG_FILE) as f: return json.load(f)
    except: return {"elevenlabs":"","groq":"","minimax":""}

def save_config(d):
    with open(CONFIG_FILE,"w") as f: json.dump(d,f)

def beep_error():
    try: threading.Thread(target=lambda:winsound.MessageBeep(winsound.MB_ICONHAND),daemon=True).start()
    except: pass

def remover_parenteses(t):
    t=re.sub(r'\(.*?\)','',t)  # remove ()
    t=re.sub(r'\[.*?\]','',t)  # remove []
    return re.sub(r' +',' ',t).strip()

def find_ffmpeg():
    import shutil
    if shutil.which("ffmpeg"): return shutil.which("ffmpeg")
    try:
        import imageio_ffmpeg
        path=imageio_ffmpeg.get_ffmpeg_exe()
        if path and os.path.exists(path): return path
    except: pass
    candidates=[
        r"C:fmpeginfmpeg.exe",
        r"C:fmpegfmpeg.exe",
        os.path.join(os.path.dirname(os.path.abspath(__file__)),"ffmpeg.exe"),
    ]
    for c in candidates:
        if os.path.exists(c): return c
    return None

def baixar_audio_tiktok(url):
    tmp=tempfile.mkdtemp()
    ffmpeg=find_ffmpeg()
    
    base_opts={
        "outtmpl": os.path.join(tmp,"audio.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "http_headers": {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Referer": "https://www.tiktok.com/",
        },
        "extractor_args": {"tiktok": {"webpage_download": ["true"]}},
    }
    
    if ffmpeg:
        base_opts.update({
            "format": "bestaudio/best",
            "postprocessors": [{"key":"FFmpegExtractAudio","preferredcodec":"mp3","preferredquality":"128"}],
            "prefer_ffmpeg": True,
            "ffmpeg_location": os.path.dirname(ffmpeg),
        })
    else:
        base_opts["format"] = "bestaudio/best"
    
    with yt_dlp.YoutubeDL(base_opts) as y:
        y.download([url])
    
    for f in sorted(os.listdir(tmp)):
        if f.startswith("audio"): return os.path.join(tmp,f)
    raise FileNotFoundError("Failed to download audio — check the URL and try again")

def transcrever_audio(path,key):
    ext=os.path.splitext(path)[1]
    with httpx.Client(timeout=120) as c:
        with open(path,"rb") as f:
            r=c.post("https://api.elevenlabs.io/v1/speech-to-text",
                headers={"xi-api-key":key},
                files={"file":(f"audio{ext}",f,"audio/mpeg")},
                data={"model_id":"scribe_v2","diarize":"true"})
    if r.status_code!=200: raise Exception(f"ElevenLabs {r.status_code}: {r.text}")
    d=r.json(); txt=remover_parenteses(d.get("text","").strip())
    words=d.get("words",[])
    if not words: return txt,txt
    L,sa,ta=[],None,[]
    for w in words:
        s,t=w.get("speaker_id","?"),w.get("text","")
        if s!=sa:
            if ta and sa:
                b=remover_parenteses(''.join(ta).strip())
                if b: L.append(f"{sa}:\n{b}\n")
            sa,ta=s,[t+" "]
        else: ta.append(t+" ")
    if ta and sa:
        b=remover_parenteses(''.join(ta).strip())
        if b: L.append(f"{sa}:\n{b}\n")
    return txt,"\n".join(L)

def traduzir(texto,key,pessoa,lang):
    texto=remover_parenteses(texto)
    instr=("Convert EVERYTHING to third person (he/she based on narrator gender from context)."
           if pessoa=="terceira" else "Convert EVERYTHING to first person (I/ich/je/yo), as if the narrator speaks directly.")
    prompt=f"""You are an expert translator and narrative adapter.

Task:
1. Translate the text below to {lang}.
2. {instr}
3. Replace 10-20% of words with synonyms that preserve meaning.
4. Keep EXACTLY the same sentence order and meaning.
5. Do NOT invent information. Do NOT cut content.
6. Output MUST be in {lang}.

Respond EXACTLY in this format and nothing else:

{lang.upper()} SCRIPT:

[complete translated text in {lang} — NO placeholder text, write the actual translation]

---

{lang.upper()} SCRIPT GUIDE:

[first sentence in {lang}]
[translation of that sentence in Brazilian Portuguese]

[next sentence in {lang}]
[next translation in Brazilian Portuguese]

Text to translate:
{texto}"""
    with httpx.Client(timeout=60) as c:
        r=c.post("https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization":f"Bearer {key}","Content-Type":"application/json"},
            json={"model":"llama-3.3-70b-versatile","messages":[{"role":"user","content":prompt}],"max_tokens":4096})
    if r.status_code!=200: raise Exception(f"Groq {r.status_code}: {r.text}")
    return r.json()["choices"][0]["message"]["content"].strip()

def gerar_audio(texto,key):
    with httpx.Client(timeout=120) as c:
        r=c.post("https://api.minimaxi.chat/v1/t2a_v2",
            headers={"Authorization":f"Bearer {key}","Content-Type":"application/json"},
            json={"model":"speech-2.8-hd","text":texto,"stream":False,"output_format":"hex",
                  "language_boost":"German",
                  "voice_setting":{"voice_id":MINIMAX_VOICE,"speed":1.0,"vol":1.0,"pitch":0},
                  "audio_setting":{"format":"mp3","sample_rate":32000,"bitrate":128000,"channel":1}})
    if r.status_code!=200: raise Exception(f"Minimax {r.status_code}: {r.text}")
    h=r.json().get("data",{}).get("audio","")
    if not h: raise Exception("No audio returned")
    return bytes.fromhex(h)

# ─── MODAL ────────────────────────────────────────────────────────────────────
class Modal(ctk.CTkToplevel):
    def __init__(self,parent,title,type_="info",keys_data=None,message=""):
        super().__init__(parent)
        self.overrideredirect(True)
        self.configure(fg_color=CARD)
        self.attributes("-alpha",0.0,"-topmost",True)
        is_s=(type_=="status")
        w=420 if is_s else 360; h=310 if is_s else 170
        px=parent.winfo_rootx()+parent.winfo_width()//2-w//2
        py=parent.winfo_rooty()+parent.winfo_height()//2-h//2
        self.geometry(f"{w}x{h}+{px}+{py}")
        self._dx=self._dy=0
        self._build(title,type_,keys_data,message,is_s)
        self._fade(0.0)
        if type_ in ("error","warning"): beep_error()

    def _build(self,title,type_,kd,msg,is_s):
        bar=ctk.CTkFrame(self,fg_color=CARD2,corner_radius=0,height=44)
        bar.pack(fill="x"); bar.pack_propagate(False)
        cc={"info":ACC,"error":RED,"warning":YELLOW,"status":ACC}.get(type_,ACC)
        ic={"info":"ℹ","error":"✕","warning":"⚠","status":"◈"}.get(type_,"ℹ")
        ctk.CTkLabel(bar,text=ic,text_color=cc,font=ctk.CTkFont("Segoe UI",13,"bold")).pack(side="left",padx=(14,7),pady=11)
        ctk.CTkLabel(bar,text=title,text_color=TEXT,font=ctk.CTkFont("Segoe UI",11,"bold")).pack(side="left")
        ctk.CTkButton(bar,text="✕",width=32,height=26,corner_radius=6,fg_color="transparent",
            hover_color=RED,text_color=MUTED,font=ctk.CTkFont("Segoe UI",10),
            command=self.destroy).pack(side="right",padx=7,pady=9)
        body=ctk.CTkFrame(self,fg_color="transparent")
        body.pack(fill="both",expand=True,padx=18,pady=14)
        if is_s and kd:
            for k,(ic2,lb) in {"elevenlabs":("🎙","ElevenLabs"),"groq":("🧠","Groq"),"minimax":("🔊","Minimax")}.items():
                ok=bool(kd.get(k,"").strip())
                row=ctk.CTkFrame(body,fg_color=CARD2,corner_radius=12,height=52)
                row.pack(fill="x",pady=(0,9)); row.pack_propagate(False)
                inn=ctk.CTkFrame(row,fg_color="transparent"); inn.pack(fill="both",expand=True,padx=14,pady=10)
                ctk.CTkLabel(inn,text=ic2,font=ctk.CTkFont("Segoe UI",16),text_color=TEXT,width=26).pack(side="left",padx=(0,9))
                ctk.CTkLabel(inn,text=lb,text_color=TEXT,font=ctk.CTkFont("Segoe UI",11,"bold"),anchor="w").pack(side="left",fill="x",expand=True)
                ctk.CTkLabel(inn,text="● Configured" if ok else "● Missing",
                    text_color=GREEN if ok else RED,font=ctk.CTkFont("Segoe UI",10)).pack(side="right")
        else:
            ctk.CTkLabel(body,text=msg,text_color=TEXT,font=ctk.CTkFont("Segoe UI",11),
                wraplength=310,justify="left").pack(anchor="w",pady=(4,0))
        ctk.CTkButton(self,text="Close" if is_s else "OK",command=self.destroy,height=36,
            corner_radius=10,fg_color=ACC,hover_color=ACC_H,text_color=WHITE,
            font=ctk.CTkFont("Segoe UI",11,"bold")).pack(pady=(0,14),padx=18,fill="x")

    def _fade(self,a):
        a=min(a+0.09,1.0); self.attributes("-alpha",a)
        if a<1.0: self.after(12,lambda:self._fade(a))

def show_modal(p,title,msg="",type_="info"):
    m=Modal(p,title,type_=type_,message=msg); m.grab_set(); m.lift(); m.focus_force()
def show_status(p,d):
    m=Modal(p,"API Key Status",type_="status",keys_data=d); m.grab_set(); m.lift()

# ─── LANG PICKER ─────────────────────────────────────────────────────────────
class LangPicker(ctk.CTkToplevel):
    def __init__(self,parent,on_select):
        super().__init__(parent)
        self.overrideredirect(True)
        self.configure(fg_color=CARD)
        self.attributes("-alpha",0.0,"-topmost",True)
        w,h=360,360
        px=parent.winfo_rootx()+parent.winfo_width()//2-w//2
        py=parent.winfo_rooty()+parent.winfo_height()//2-h//2
        self.geometry(f"{w}x{h}+{px}+{py}")
        self._on=on_select

        bar=ctk.CTkFrame(self,fg_color=CARD2,corner_radius=0,height=48)
        bar.pack(fill="x"); bar.pack_propagate(False)
        ctk.CTkLabel(bar,text="🌐  Select Language",text_color=TEXT,
            font=ctk.CTkFont("Segoe UI",12,"bold")).pack(side="left",padx=16,pady=12)
        ctk.CTkButton(bar,text="✕",width=32,height=26,corner_radius=6,
            fg_color="transparent",hover_color=RED,text_color=MUTED,
            command=self.destroy).pack(side="right",padx=8,pady=11)
        ctk.CTkLabel(self,text="Choose the target language",text_color=MUTED,
            font=ctk.CTkFont("Segoe UI",10)).pack(pady=(14,10))
        grid=ctk.CTkFrame(self,fg_color="transparent")
        grid.pack(padx=20,fill="x")
        grid.columnconfigure(0,weight=1); grid.columnconfigure(1,weight=1)
        for i,(lang,flag) in enumerate(LANGUAGES.items()):
            f=ctk.CTkFrame(grid,fg_color=CARD2,corner_radius=14,cursor="hand2")
            f.grid(row=i//2,column=i%2,padx=6,pady=6,sticky="ew")
            cv=ctk.CTkCanvas(f,width=154,height=72,bg=CARD2,highlightthickness=0)
            cv.pack(padx=1,pady=1)
            def draw(c,fl,l,h):
                c.delete("all"); c.configure(bg=CARD3 if h else CARD2)
                if h: c.create_rectangle(0,0,160,80,outline=ACC,width=2)
                c.create_text(36,40,text=fl,font=("Segoe UI",26))
                c.create_text(75,30,text=l,fill=WHITE if h else TEXT,font=("Segoe UI",12,"bold"),anchor="w")
                c.create_text(75,50,text="Select",fill=ACC if h else MUTED,font=("Segoe UI",9),anchor="w")
            draw(cv,flag,lang,False)
            cv.bind("<Enter>",lambda e,c=cv,fl=flag,l=lang:draw(c,fl,l,True))
            cv.bind("<Leave>",lambda e,c=cv,fl=flag,l=lang:draw(c,fl,l,False))
            cv.bind("<Button-1>",lambda e,l=lang:(self._on(l),self.destroy()))
        self._fade(0.0)

    def _fade(self,a):
        a=min(a+0.09,1.0); self.attributes("-alpha",a)
        if a<1.0: self.after(12,lambda:self._fade(a))


# ─── LOADING OVERLAY ─────────────────────────────────────────────────────────
class LoadingOverlay:
    """Simple in-app loading overlay — no Toplevel, no event blocking"""
    def __init__(self, parent, title="Processing"):
        self._parent = parent
        self._closed = False
        self._frame = 0
        self._title = title

        # Overlay: same color as app bg but slightly darker to dim content
        self._bg = ctk.CTkFrame(parent, fg_color="#08080e", corner_radius=0)
        self._bg.place(x=0, y=0, relwidth=1, relheight=1)
        # Stipple pattern to fake transparency — dots let bg show through
        import tkinter as tk
        self._stipple_cv = tk.Canvas(self._bg, bg="#08080e",
            highlightthickness=0)
        self._stipple_cv.place(x=0, y=0, relwidth=1, relheight=1)
        # Draw stipple rectangle to simulate 60% opacity
        self._stipple_cv.bind("<Configure>", lambda e: (
            self._stipple_cv.delete("all"),
            self._stipple_cv.create_rectangle(0, 0, e.width, e.height,
                fill="#08080e", stipple="gray50", outline="")
        ))

        # Card in center
        card = ctk.CTkFrame(self._bg, fg_color=CARD, corner_radius=24, width=300, height=180)
        card.place(relx=0.5, rely=0.5, anchor="center")
        card.pack_propagate(False)

        # Spinner canvas
        self._cv = ctk.CTkCanvas(card, width=60, height=60, bg=CARD, highlightthickness=0)
        self._cv.pack(pady=(24,8))

        ctk.CTkLabel(card, text=title, text_color=TEXT,
            font=ctk.CTkFont("Segoe UI",13,"bold"), fg_color="transparent").pack()

        self._sub = ctk.CTkLabel(card, text="Processing...", text_color=MUTED,
            font=ctk.CTkFont("Segoe UI",9), fg_color="transparent")
        self._sub.pack(pady=(4,0))

        self._msgs = ["Processing...","Almost there...","Hang tight...","Working on it...","Just a moment..."]
        self._mi = 0
        self._animate()

    def _animate(self):
        if self._closed: return
        self._frame += 1
        f = self._frame
        try:
            self._cv.delete("all")
            self._cv.create_oval(4,4,56,56, outline=CARD3, width=4)
            angle = (f*8) % 360
            self._cv.create_arc(4,4,56,56, start=angle, extent=260,
                outline=ACC, width=4, style="arc")
            pulse = abs(math.sin(f*0.08))
            r = int(5+pulse*4)
            self._cv.create_oval(30-r,30-r,30+r,30+r, fill=ACC, outline="")
            if f % 55 == 0:
                self._mi = (self._mi+1) % len(self._msgs)
                self._sub.configure(text=self._msgs[self._mi])
            self._parent.after(16, self._animate)
        except: pass

    def close(self):
        if self._closed: return
        self._closed = True
        try: self._bg.destroy()
        except: pass

# ─── UPDATE MODAL ────────────────────────────────────────────────────────────
class UpdateModal(ctk.CTkToplevel):
    def __init__(self, parent, version, exe_url):
        super().__init__(parent)
        self.overrideredirect(True)
        self.configure(fg_color=CARD)
        self.attributes("-alpha",0.0,"-topmost",True)
        self._exe_url = exe_url
        self._parent = parent
        w,h=380,220
        px=parent.winfo_rootx()+parent.winfo_width()//2-w//2
        py=parent.winfo_rooty()+parent.winfo_height()//2-h//2
        self.geometry(f"{w}x{h}+{px}+{py}")
        self._build(version)
        self._fade(0.0)

    def _build(self, version):
        bar=ctk.CTkFrame(self,fg_color=CARD2,corner_radius=0,height=44)
        bar.pack(fill="x"); bar.pack_propagate(False)
        ctk.CTkLabel(bar,text="⬆",text_color=GREEN,
            font=ctk.CTkFont("Segoe UI",13,"bold")).pack(side="left",padx=(14,7),pady=11)
        ctk.CTkLabel(bar,text="Update Available",text_color=TEXT,
            font=ctk.CTkFont("Segoe UI",11,"bold")).pack(side="left")
        ctk.CTkButton(bar,text="✕",width=32,height=26,corner_radius=6,
            fg_color="transparent",hover_color=RED,text_color=MUTED,
            command=self.destroy).pack(side="right",padx=7,pady=9)

        body=ctk.CTkFrame(self,fg_color="transparent")
        body.pack(fill="both",expand=True,padx=20,pady=16)
        ctk.CTkLabel(body,text=f"Version {version} is available!",
            text_color=TEXT,font=ctk.CTkFont("Segoe UI",13,"bold")).pack(pady=(0,6))
        ctk.CTkLabel(body,text="The app will update and restart automatically.",
            text_color=MUTED,font=ctk.CTkFont("Segoe UI",10)).pack(pady=(0,16))

        self._status=ctk.CTkLabel(body,text="",text_color=MUTED,
            font=ctk.CTkFont("Segoe UI",10))
        self._status.pack(pady=(0,10))

        self._prog=ctk.CTkProgressBar(body,height=3,corner_radius=2,
            fg_color=CARD3,progress_color=ACC)
        self._prog.pack(fill="x",pady=(0,12))
        self._prog.set(0)

        row=ctk.CTkFrame(body,fg_color="transparent"); row.pack()
        self._update_btn=ctk.CTkButton(row,text="Update Now",command=self._do_update,
            height=36,width=140,corner_radius=10,
            fg_color=GREEN,hover_color="#26b87f",text_color="#000000",
            font=ctk.CTkFont("Segoe UI",11,"bold"))
        self._update_btn.pack(side="left",padx=(0,8))
        ctk.CTkButton(row,text="Later",command=self.destroy,
            height=36,width=90,corner_radius=10,
            fg_color=DARK_BTN,hover_color=DARK_H,text_color=MUTED,
            font=ctk.CTkFont("Segoe UI",11)).pack(side="left")

    def _do_update(self):
        self._update_btn.configure(state="disabled",text="Updating...")
        self._prog.set(0.1)

        def on_progress(status, msg):
            if status=="downloading":
                self.after(0,lambda:self._status.configure(text="Downloading..."))
                self.after(0,lambda:self._prog.set(0.5))
            elif status=="installing":
                self.after(0,lambda:self._status.configure(text="Installing..."))
                self.after(0,lambda:self._prog.set(0.9))
            elif status=="done":
                self.after(0,lambda:self._status.configure(text="Done! Restarting..."))
                self.after(0,lambda:self._prog.set(1.0))
                self.after(1500,lambda:self._parent.destroy())
            elif status=="error":
                self.after(0,lambda:self._status.configure(
                    text=f"Error: {msg}",text_color=RED))

        do_update(self._exe_url, on_progress)

    def _fade(self,a):
        a=min(a+0.09,1.0); self.attributes("-alpha",a)
        if a<1.0: self.after(12,lambda:self._fade(a))

# ─── SPLASH ───────────────────────────────────────────────────────────────────
class SplashWindow(ctk.CTk):
    def __init__(self,on_done):
        super().__init__(fg_color=BG)
        self.overrideredirect(True)
        self._on_done=on_done
        w,h=500,310
        sw=self.winfo_screenwidth(); sh=self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{(sw-w)//2}+{(sh-h)//2}")
        self._f=0; self._prog=0.0; self._si=0
        self._steps=[(0.2,"Loading..."),(0.5,"Checking config..."),(0.8,"Preparing..."),(1.0,"Ready!")]
        import random
        self._pts=[{"x":random.uniform(0,w),"y":random.uniform(0,h),
            "vx":random.uniform(-0.6,0.6),"vy":random.uniform(-0.6,0.6),
            "r":random.uniform(1.5,3.5)} for _ in range(28)]
        cv=ctk.CTkCanvas(self,width=w,height=h,bg=BG,highlightthickness=0)
        cv.place(x=0,y=0); self._cv=cv
        self._lf=ctk.CTkFrame(self,width=82,height=82,corner_radius=24,fg_color=CARD2)
        self._lf.place(relx=0.5,rely=0.27,anchor="center")
        ctk.CTkLabel(self._lf,text="V",text_color=ACC,font=ctk.CTkFont("Segoe UI",36,"bold")).place(relx=0.5,rely=0.5,anchor="center")
        ctk.CTkLabel(self,text="Volkstimme",text_color=TEXT,fg_color="transparent",
            font=ctk.CTkFont("Segoe UI",26,"bold")).place(relx=0.5,rely=0.56,anchor="center")
        ctk.CTkLabel(self,text="Content Studio",text_color=MUTED,fg_color="transparent",
            font=ctk.CTkFont("Segoe UI",10)).place(relx=0.5,rely=0.66,anchor="center")
        self._bar=ctk.CTkProgressBar(self,width=260,height=3,corner_radius=2,fg_color=CARD3,progress_color=ACC)
        self._bar.place(relx=0.5,rely=0.81,anchor="center"); self._bar.set(0)
        self._slbl=ctk.CTkLabel(self,text="Starting...",text_color=MUTED,fg_color="transparent",
            font=ctk.CTkFont("Segoe UI",9))
        self._slbl.place(relx=0.5,rely=0.90,anchor="center")
        self._animate()

    def _animate(self):
        self._f+=1; self._cv.delete("p")
        for p in self._pts:
            p["x"]=(p["x"]+p["vx"])%500; p["y"]=(p["y"]+p["vy"])%310
            a=0.35+math.sin(self._f*0.05+p["x"]*0.04)*0.28
            v=int(a*150); col=f"#{int(v*0.47):02x}{int(v*0.40):02x}{int(v):02x}"
            x,y,r=p["x"],p["y"],p["r"]
            self._cv.create_oval(x-r,y-r,x+r,y+r,fill=col,outline="",tags="p")
        pulse=abs(math.sin(self._f*0.06)); lv=int(22+pulse*58)
        try: self._lf.configure(fg_color=f"#{int(lv*0.47):02x}{int(lv*0.40):02x}{int(lv):02x}")
        except: pass
        if self._si<len(self._steps):
            tgt,msg=self._steps[self._si]
            if self._prog<tgt: self._prog=min(self._prog+0.007,tgt)
            else: self._slbl.configure(text=msg); self._si+=1
            self._bar.set(self._prog)
        if self._prog>=1.0: self.after(400,self._finish); return
        self.after(16,self._animate)

    def _finish(self): self.destroy(); self._on_done()

# ─── iOS CARD ─────────────────────────────────────────────────────────────────
def _lighten(h,a=30):
    r,g,b=int(h[1:3],16),int(h[3:5],16),int(h[5:7],16)
    return f"#{min(r+a,255):02x}{min(g+a,255):02x}{min(b+a,255):02x}"

def draw_ios_card(cv,icon,title,sub,color,hov,W=168,H=198):
    cv.delete("all"); bg=CARD2 if hov else CARD
    cv.configure(bg=BG)
    cv.create_rectangle(0,0,W,H,fill=BG,outline=BG)
    R=38
    def rr(x1,y1,x2,y2,r,fill):
        cv.create_arc(x1,y1,x1+r*2,y1+r*2,start=90,extent=90,fill=fill,outline=fill,style="pieslice")
        cv.create_arc(x2-r*2,y1,x2,y1+r*2,start=0,extent=90,fill=fill,outline=fill,style="pieslice")
        cv.create_arc(x1,y2-r*2,x1+r*2,y2,start=180,extent=90,fill=fill,outline=fill,style="pieslice")
        cv.create_arc(x2-r*2,y2-r*2,x2,y2,start=270,extent=90,fill=fill,outline=fill,style="pieslice")
        cv.create_rectangle(x1+r,y1,x2-r,y2,fill=fill,outline=fill)
        cv.create_rectangle(x1,y1+r,x2,y2-r,fill=fill,outline=fill)
    rr(1,1,W-1,H-1,R,bg)
    if hov:
        cv.create_arc(1,1,1+R*2,1+R*2,start=90,extent=90,outline=color,width=2,style="arc")
        cv.create_arc(W-1-R*2,1,W-1,1+R*2,start=0,extent=90,outline=color,width=2,style="arc")
        cv.create_arc(1,H-1-R*2,1+R*2,H-1,start=180,extent=90,outline=color,width=2,style="arc")
        cv.create_arc(W-1-R*2,H-1-R*2,W-1,H-1,start=270,extent=90,outline=color,width=2,style="arc")
        cv.create_line(1+R,1,W-1-R,1,fill=color,width=2)
        cv.create_line(1+R,H-1,W-1-R,H-1,fill=color,width=2)
        cv.create_line(1,1+R,1,H-1-R,fill=color,width=2)
        cv.create_line(W-1,1+R,W-1,H-1-R,fill=color,width=2)
    cx=W//2; icy=56; ir=30
    cv.create_oval(cx-ir,icy-ir,cx+ir,icy+ir,fill=color,outline="")
    cv.create_oval(cx-int(ir*0.7),icy-ir+4,cx+int(ir*0.7),icy,fill=_lighten(color,40),outline="")
    cv.create_text(cx,icy,text=icon,font=("Segoe UI",20))
    cv.create_text(cx,H-80,text=title,fill=WHITE,font=("Segoe UI",12,"bold"))
    cv.create_text(cx,H-60,text=sub,fill=TEXT if hov else MUTED,font=("Segoe UI",8),width=W-20)
    ac=color if hov else CARD3
    cv.create_oval(cx-14,H-36,cx+14,H-8,fill=ac,outline="")
    cv.create_text(cx,H-22,text="↗",fill=WHITE,font=("Segoe UI",10,"bold"))

# ─── APP ──────────────────────────────────────────────────────────────────────
class App(ctk.CTk):
    def __init__(self):
        super().__init__(fg_color=BG)
        self.title("Volkstimme")
        self.geometry("1100x760")
        self.resizable(False,False)
        # Set window icon
        try:
            import os, sys
            if getattr(sys,"frozen",False):
                base=sys._MEIPASS
            else:
                base=os.path.dirname(os.path.abspath(__file__))
            ico=os.path.join(base,"volkstimme.ico")
            if os.path.exists(ico):
                self.iconbitmap(ico)
        except: pass
        self.config_data=load_config()
        self._audio_bytes=None
        self._current=None
        # Single container — pages pack/unpack here
        self._container=ctk.CTkFrame(self,fg_color=BG,corner_radius=0)
        self._container.pack(fill="both",expand=True)
        self._pages={}
        self._build_all()

    def _build_all(self):
        self._pages["menu"]     = self._mk_menu()
        self._pages["tiktok"]   = self._mk_tiktok()
        self._pages["trans3"]   = self._mk_translate("3rd")
        self._pages["trans1"]   = self._mk_translate("1st")
        self._pages["audio"]    = self._mk_audio()
        self._pages["silence"]  = self._mk_silence()
        self._pages["settings"] = self._mk_settings()

    def show(self):
        self.deiconify()
        self._goto("menu")
        # Check for updates silently in background
        def on_update(version, exe_url):
            self.after(0, lambda: UpdateModal(self, version, exe_url).grab_set())
        check_for_update(on_update)

    def _goto(self,key):
        if self._current and self._current in self._pages:
            self._pages[self._current].pack_forget()
        self._current=key
        self._pages[key].pack(fill="both",expand=True)

    def _back(self): self._goto("menu")

    # ── MENU ──────────────────────────────────────────────────────────────────
    def _mk_menu(self):
        f=ctk.CTkFrame(self._container,fg_color=BG,corner_radius=0)
        # Logo top — big centered V icon only
        top=ctk.CTkFrame(f,fg_color=SURFACE,height=140,corner_radius=0)
        top.pack(fill="x"); top.pack_propagate(False)
        cv=ctk.CTkCanvas(top,width=100,height=100,bg=SURFACE,highlightthickness=0)
        cv.place(relx=0.5,rely=0.5,anchor="center")
        self._logo_cv=cv; self._lf2=0; self._animate_logo()
        # Cards
        mid=ctk.CTkFrame(f,fg_color=BG); mid.pack(fill="both",expand=True)
        row=ctk.CTkFrame(mid,fg_color=BG); row.place(relx=0.5,rely=0.46,anchor="center")
        for key,icon,title,sub,col in [
            ("tiktok","🎵","TikTok","Transcribe",ACC),
            ("trans","🌐","Translate","Adapt script","#5b8af5"),
            ("audio","🔊","Audio","Voiceover",PINK),
            ("silence","✂️","Silence Cut","Remove silence","#2d8a6e"),
            ("settings","⚙️","API Keys","Configure","#3a3a5c"),
        ]:
            self._mk_card(row,icon,title,sub,col,key).pack(side="left",padx=14)
        ctk.CTkLabel(mid,text="Select a tool to get started",text_color=MUTED,
            font=ctk.CTkFont("Segoe UI",11)).place(relx=0.5,rely=0.90,anchor="center")
        return f

    def _mk_card(self,parent,icon,title,sub,col,key):
        W,H=168,198
        outer=ctk.CTkFrame(parent,fg_color="transparent",width=W,height=H,cursor="hand2")
        outer.pack_propagate(False)
        cv=ctk.CTkCanvas(outer,width=W,height=H,bg=BG,highlightthickness=0)
        cv.pack()
        draw_ios_card(cv,icon,title,sub,col,False,W,H)
        cv.bind("<Enter>",lambda e:draw_ios_card(cv,icon,title,sub,col,True,W,H))
        cv.bind("<Leave>",lambda e:draw_ios_card(cv,icon,title,sub,col,False,W,H))
        def click(e,k=key):
            if k=="trans": self._translate_picker()
            else: self._goto(k)
        cv.bind("<Button-1>",click)
        return outer

    def _translate_picker(self):
        ov=ctk.CTkFrame(self._pages["menu"],fg_color="#000000",corner_radius=0)
        ov.place(x=0,y=0,relwidth=1,relheight=1)
        box=ctk.CTkFrame(ov,fg_color=CARD,corner_radius=28,width=460,height=250)
        box.place(relx=0.5,rely=0.5,anchor="center"); box.pack_propagate(False)
        ctk.CTkLabel(box,text="Choose Translation Mode",text_color=TEXT,
            font=ctk.CTkFont("Segoe UI",16,"bold")).pack(pady=(30,6))
        ctk.CTkLabel(box,text="How should the narrator be adapted?",text_color=MUTED,
            font=ctk.CTkFont("Segoe UI",10)).pack(pady=(0,22))
        r=ctk.CTkFrame(box,fg_color="transparent"); r.pack()
        def pick(k): ov.destroy(); self._goto(k)
        ctk.CTkButton(r,text="🔵  3rd Person",command=lambda:pick("trans3"),height=48,width=172,
            corner_radius=16,fg_color=ACC,hover_color=ACC_H,text_color=WHITE,
            font=ctk.CTkFont("Segoe UI",12,"bold")).pack(side="left",padx=10)
        ctk.CTkButton(r,text="🟣  1st Person",command=lambda:pick("trans1"),height=48,width=172,
            corner_radius=16,fg_color=PINK,hover_color=PINK_H,text_color=WHITE,
            font=ctk.CTkFont("Segoe UI",12,"bold")).pack(side="left",padx=10)
        ctk.CTkButton(box,text="Cancel",command=ov.destroy,height=32,
            fg_color="transparent",hover_color=CARD2,text_color=MUTED,
            font=ctk.CTkFont("Segoe UI",10)).pack(pady=(16,0))

    def _animate_logo(self):
        try:
            self._lf2+=1; f=self._lf2; c=self._logo_cv; c.delete("all")
            cx,cy=50,50
            pulse=abs(math.sin(f*0.04)); r=int(36+pulse*8)
            rv=int(pulse*100)
            c.create_oval(cx-r,cy-r,cx+r,cy+r,outline=f"#{int(rv*0.47):02x}{int(rv*0.40):02x}{int(rv):02x}",width=2)
            r2=int(28+pulse*5); rv2=int(pulse*60)
            c.create_oval(cx-r2,cy-r2,cx+r2,cy+r2,outline=f"#{int(rv2*0.47):02x}{int(rv2*0.40):02x}{int(rv2):02x}",width=1)
            c.create_oval(cx-24,cy-24,cx+24,cy+24,fill=ACC,outline="")
            c.create_text(cx,cy,text="V",fill=WHITE,font=("Segoe UI",22,"bold"))
            self._logo_cv.after(30,self._animate_logo)
        except: pass

    # ── PAGE HELPERS ──────────────────────────────────────────────────────────
    def _page_wrap(self,title_icon,title_text):
        """Returns (outer_frame, body_frame) — outer goes in _pages, body gets content"""
        outer=ctk.CTkFrame(self._container,fg_color=BG,corner_radius=0)
        # Header bar — plain CTkFrame, NOT inside scrollable
        bar=ctk.CTkFrame(outer,height=62,corner_radius=0,fg_color=SURFACE)
        bar.pack(fill="x",side="top"); bar.pack_propagate(False)
        ctk.CTkButton(bar,text="← Back",width=78,height=30,corner_radius=20,
            fg_color=CARD2,hover_color=CARD3,text_color=MUTED,
            font=ctk.CTkFont("Segoe UI",10),command=self._back).pack(side="left",padx=14,pady=16)
        ctk.CTkLabel(bar,text=title_icon,width=34,height=34,fg_color=CARD2,
            corner_radius=10,font=ctk.CTkFont("Segoe UI",16)).pack(side="left",pady=14,padx=(0,10))
        ctk.CTkLabel(bar,text=title_text,text_color=TEXT,
            font=ctk.CTkFont("Segoe UI",14,"bold")).pack(side="left",pady=14)
        ctk.CTkFrame(outer,height=1,fg_color=CARD3).pack(fill="x",side="top")
        # Scrollable content area
        scroll=ctk.CTkScrollableFrame(outer,fg_color=BG,corner_radius=0,
            scrollbar_button_color=CARD3,scrollbar_button_hover_color=CARD2)
        scroll.pack(fill="both",expand=True,side="top")
        body=ctk.CTkFrame(scroll,fg_color="transparent")
        body.pack(fill="x",padx=48,pady=20)
        return outer,body

    def _lbl(self,p,t):
        ctk.CTkLabel(p,text=t.upper(),text_color=MUTED,
            font=ctk.CTkFont("Segoe UI",8,"bold"),anchor="w").pack(anchor="w",pady=(0,6))

    def _tbox(self,p,h=200,edit=False):
        t=ctk.CTkTextbox(p,height=h,corner_radius=14,border_width=1,
            border_color=CARD3,fg_color=CARD,text_color=TEXT,
            font=ctk.CTkFont("Consolas",11),
            scrollbar_button_color=CARD2,scrollbar_button_hover_color=CARD3,wrap="word")
        t.pack(fill="x",pady=(0,4))
        if not edit: t.configure(state="disabled")
        return t

    def _pill_btn(self,p,text,cmd,bg=ACC,hov=ACC_H,side=None,px=0):
        b=ctk.CTkButton(p,text=text,command=cmd,height=42,corner_radius=21,
            fg_color=bg,hover_color=hov,text_color=WHITE,font=ctk.CTkFont("Segoe UI",11,"bold"))
        if side: b.pack(side=side,padx=px)
        else: b.pack(anchor="w")
        return b

    def _wlog(self,w,msg,clear=False):
        w.configure(state="normal")
        if clear: w.delete("0.0","end")
        w.insert("end",msg); w.see("end")
        w.configure(state="disabled")

    def _wcopy(self,w):
        self.clipboard_clear()
        w.configure(state="normal")
        self.clipboard_append(w.get("0.0","end").strip())
        w.configure(state="disabled")

    def _wsave(self,w):
        p=filedialog.asksaveasfilename(defaultextension=".txt",filetypes=[("Text","*.txt")])
        if p:
            w.configure(state="normal"); ct=w.get("0.0","end").strip(); w.configure(state="disabled")
            with open(p,"w",encoding="utf-8") as f: f.write(ct)

    # ── TIKTOK ────────────────────────────────────────────────────────────────
    def _mk_tiktok(self):
        outer,body=self._page_wrap("🎵","TikTok Transcription")
        self._lbl(body,"Video URL")
        row=ctk.CTkFrame(body,fg_color="transparent"); row.pack(fill="x",pady=(0,18))
        self.tt_url=ctk.CTkEntry(row,height=46,corner_radius=23,border_width=1,
            border_color=CARD3,fg_color=CARD,text_color=TEXT,font=ctk.CTkFont("Consolas",11),
            placeholder_text="https://www.tiktok.com/@user/video/...",placeholder_text_color=MUTED)
        self.tt_url.pack(side="left",fill="x",expand=True,padx=(0,10))
        self._pill_btn(row,"⬇  Transcribe",self.run_tiktok,ACC,ACC_H,"left")
        self._lbl(body,"Transcription")
        self.tt_out=self._tbox(body,340,edit=True)
        r2=ctk.CTkFrame(body,fg_color="transparent"); r2.pack(fill="x",pady=(8,28))
        self._pill_btn(r2,"💾  Save .txt",lambda:self._wsave(self.tt_out),PINK,PINK_H,"left",(0,8))
        self._pill_btn(r2,"📋  Copy",lambda:self._wcopy(self.tt_out),DBTN,DBTN_H,"left")
        return outer

    def run_tiktok(self):
        self.config_data = load_config()
        url = self.tt_url.get().strip()
        if not url:
            show_modal(self,"Missing URL","Paste a TikTok URL.",type_="warning"); return
        key = self.config_data.get("elevenlabs","")
        if not key:
            show_modal(self,"Missing Key","Add your ElevenLabs key in API Settings.",type_="error"); return

        # Clear output
        self.tt_out.configure(state="normal")
        self.tt_out.delete("0.0","end")
        self.tt_out.configure(state="disabled")

        loading = LoadingOverlay(self, "Transcribing")
        result_box = [None]; error_box = [None]

        def worker():
            import traceback as tb
            try:
                with httpx.Client(timeout=15) as c:
                    r=c.get("https://api.elevenlabs.io/v1/user",headers={"xi-api-key":key})
                if r.status_code==401:
                    error_box[0]="❌ API key inválida! Verifique em API Settings."; return
                if r.status_code!=200:
                    error_box[0]=f"❌ API error {r.status_code}"; return
                path=baixar_audio_tiktok(url)
                _,txt=transcrever_audio(path,key)
                try: os.remove(path)
                except: pass
                result_box[0]="done:"+txt
            except Exception:
                error_box[0]="❌ Erro:\n"+tb.format_exc()

        def check():
            val=result_box[0]; err=error_box[0]
            if err:
                loading.close()
                self.tt_out.configure(state="normal")
                self.tt_out.insert("end",err)
                self.tt_out.configure(state="disabled")
                beep_error(); return
            if val and val.startswith("done:"):
                loading.close()
                self.tt_out.configure(state="normal")
                self.tt_out.insert("end",val[5:])
                self.tt_out.configure(state="disabled")
                return
            self.after(300, check)

        threading.Thread(target=worker,daemon=True).start()
        self.after(300, check)

    # ── TRANSLATE ─────────────────────────────────────────────────────────────
    def _mk_translate(self,mode):
        icon="🌐" if mode=="3rd" else "✍️"
        title="Translate — 3rd Person" if mode=="3rd" else "Translate — 1st Person"
        outer,body=self._page_wrap(icon,title)
        self._lbl(body,"Source Text")
        tin=ctk.CTkTextbox(body,height=160,corner_radius=14,border_width=1,
            border_color=CARD3,fg_color=CARD,text_color=TEXT,font=ctk.CTkFont("Consolas",11),
            scrollbar_button_color=CARD2,scrollbar_button_hover_color=CARD3,wrap="word")
        tin.pack(fill="x",pady=(0,4))
        btn_row=ctk.CTkFrame(body,fg_color="transparent"); btn_row.pack(fill="x",pady=(10,0))
        lbl_text="🌐  Translate" if mode=="3rd" else "✍️  Translate"
        self._pill_btn(btn_row,lbl_text,lambda m=mode,t=tin:self.run_translate(m,t),ACC,ACC_H,"left")
        ctk.CTkFrame(body,fg_color="transparent",height=14).pack()
        self._lbl(body,"Adapted Script")
        tout=self._tbox(body,280,edit=False)
        r2=ctk.CTkFrame(body,fg_color="transparent"); r2.pack(fill="x",pady=(8,28))
        self._pill_btn(r2,"💾  Save .txt",lambda w=tout:self._wsave(w),PINK,PINK_H,"left",(0,8))
        self._pill_btn(r2,"📋  Copy",lambda w=tout:self._wcopy(w),DBTN,DBTN_H,"left")
        if mode=="3rd": self.t3_in=tin; self.t3_out=tout
        else: self.t1_in=tin; self.t1_out=tout
        return outer

    def run_translate(self,mode,tin):
        self.config_data=load_config()
        txt=tin.get("0.0","end").strip()
        if not txt: show_modal(self,"Empty","Paste source text.",type_="warning"); return
        key=self.config_data.get("groq","")
        if not key: show_modal(self,"Missing Key","No Groq key.",type_="error"); return
        tout=self.t3_out if mode=="3rd" else self.t1_out

        def after_pick(lang):
            tout.configure(state="normal"); tout.delete("0.0","end"); tout.configure(state="disabled")
            loading=LoadingOverlay(self,"Translating")
            result_box=[None]; error_box=[None]

            def worker():
                import traceback as tb
                try:
                    pessoa="terceira" if mode=="3rd" else "primeira"
                    r=traduzir(txt,key,pessoa,lang)
                    result_box[0]="done:"+r
                except Exception:
                    error_box[0]="❌ Erro:\n"+tb.format_exc()

            def check():
                val=result_box[0]; err=error_box[0]
                if err:
                    loading.close()
                    tout.configure(state="normal"); tout.insert("end",err); tout.configure(state="disabled")
                    beep_error(); return
                if val and val.startswith("done:"):
                    loading.close()
                    tout.configure(state="normal"); tout.insert("end",val[5:]); tout.configure(state="disabled")
                    return
                self.after(300,check)

            threading.Thread(target=worker,daemon=True).start()
            self.after(300,check)

        LangPicker(self,after_pick).grab_set()



    # ── AUDIO ─────────────────────────────────────────────────────────────────
    def _mk_audio(self):
        outer,body=self._page_wrap("🔊","Generate Script Audio")
        self._lbl(body,"Text")
        self.au_in=ctk.CTkTextbox(body,height=220,corner_radius=14,border_width=1,
            border_color=CARD3,fg_color=CARD,text_color=TEXT,font=ctk.CTkFont("Consolas",11),
            scrollbar_button_color=CARD2,scrollbar_button_hover_color=CARD3,wrap="word")
        self.au_in.pack(fill="x",pady=(0,4))
        r=ctk.CTkFrame(body,fg_color="transparent"); r.pack(fill="x",pady=(10,0))
        self._pill_btn(r,"🎙  Generate MP3",self.run_audio,ACC,ACC_H,"left",(0,8))
        self._pill_btn(r,"💾  Save MP3",self._save_audio,PINK,PINK_H,"left")
        ctk.CTkFrame(body,fg_color="transparent",height=14).pack()
        self._lbl(body,"Log")
        self.au_log=self._tbox(body,130,edit=False)
        return outer



    def run_audio(self):
        self.config_data = load_config()
        txt = self.au_in.get("0.0","end").strip()
        if not txt:
            show_modal(self,"Empty","Paste text first.",type_="warning"); return
        key = self.config_data.get("minimax","")
        if not key:
            show_modal(self,"Missing Key","No Minimax key.",type_="error"); return
        self._audio_bytes = None
        self.au_log.configure(state="normal")
        self.au_log.delete("0.0","end")
        self.au_log.configure(state="disabled")
        loading = LoadingOverlay(self,"Generating Audio")
        result_box = [None]
        error_box  = [None]

        def worker():
            import traceback as tb
            try:
                a = gerar_audio(txt, key)
                self._audio_bytes = a
                result_box[0] = "done:" + str(len(a))
            except Exception:
                error_box[0] = tb.format_exc()

        def check():
            val = result_box[0]
            err = error_box[0]
            if err:
                loading.close()
                self.au_log.configure(state="normal")
                self.au_log.insert("end", "Error: " + err)
                self.au_log.configure(state="disabled")
                beep_error()
                return
            if val and val.startswith("done:"):
                loading.close()
                size = val[5:]
                self.au_log.configure(state="normal")
                self.au_log.insert("end", "Audio ready! " + size + " bytes")
                self.au_log.configure(state="disabled")
                return
            self.after(300, check)

        threading.Thread(target=worker, daemon=True).start()
        self.after(300, check)

    def _save_audio(self):
        if not self._audio_bytes:
            show_modal(self,"No Audio","Generate audio first.",type_="warning"); return
        p=filedialog.asksaveasfilename(defaultextension=".mp3",filetypes=[("MP3","*.mp3")])
        if p:
            with open(p,"wb") as f: f.write(self._audio_bytes)

    # ── SETTINGS ──────────────────────────────────────────────────────────────
    # Reaper-exact configs
    # Step 1: threshold -50dB, ignore silence < 150ms, non-silent clips >= 1000ms, lead 10ms, trail 30ms
    # Step 2: threshold -38dB, same rest
    _SILENCE_STEPS = [
        {"label":"Step 1","thresh":-50,"desc":"−50 dB  ·  150ms  ·  pad 10/30ms"},
        {"label":"Step 2","thresh":-38,"desc":"−38 dB  ·  150ms  ·  pad 10/30ms"},
    ]

    def _mk_silence(self):
        outer,body=self._page_wrap("✂️","Silence Cut")
        self._silence_path=None

        self._lbl(body,"Audio File")
        file_row=ctk.CTkFrame(body,fg_color="transparent")
        file_row.pack(fill="x",pady=(0,18))
        self._silence_file_lbl=ctk.CTkLabel(file_row,text="No file selected",
            text_color=MUTED,font=ctk.CTkFont("Consolas",11),fg_color=CARD,
            corner_radius=23,anchor="w")
        self._silence_file_lbl.pack(side="left",fill="x",expand=True,ipady=12,ipadx=16,padx=(0,10))
        def pick_file():
            p=filedialog.askopenfilename(filetypes=[("Audio","*.mp3 *.wav *.m4a *.ogg")])
            if p:
                self._silence_path=p
                self._silence_file_lbl.configure(text=os.path.basename(p),text_color=TEXT)
        ctk.CTkButton(file_row,text="Browse",command=pick_file,
            height=46,width=110,corner_radius=23,fg_color=CARD2,hover_color=CARD3,
            text_color=TEXT,font=ctk.CTkFont("Segoe UI",11,"bold")).pack(side="left")

        thresh_card=ctk.CTkFrame(body,fg_color=CARD,corner_radius=14,border_width=1,border_color=CARD3)
        thresh_card.pack(fill="x",pady=(0,18))
        tc=ctk.CTkFrame(thresh_card,fg_color="transparent"); tc.pack(fill="x",padx=18,pady=18)

        top_row=ctk.CTkFrame(tc,fg_color="transparent"); top_row.pack(fill="x",pady=(0,12))
        ctk.CTkLabel(top_row,text="Silence Threshold",text_color=TEXT,
            font=ctk.CTkFont("Segoe UI",12,"bold")).pack(side="left")
        self._s1_val_lbl=ctk.CTkLabel(top_row,text="-50 dB",text_color=GREEN,
            font=ctk.CTkFont("Segoe UI",12,"bold"))
        self._s1_val_lbl.pack(side="right")

        self._s1_thresh=ctk.CTkSlider(tc,from_=-70,to=-20,number_of_steps=50,
            fg_color=CARD3,progress_color=GREEN,button_color=GREEN,
            button_hover_color="#26b87f",height=16)
        self._s1_thresh.set(-50)
        self._s1_thresh.pack(fill="x")
        self._s1_thresh.configure(command=lambda v:
            self._s1_val_lbl.configure(text=f"{int(v)} dB"))

        bot_row=ctk.CTkFrame(tc,fg_color="transparent"); bot_row.pack(fill="x",pady=(8,0))
        ctk.CTkLabel(bot_row,text="-70 dB",text_color=MUTED,
            font=ctk.CTkFont("Segoe UI",9)).pack(side="left")
        ctk.CTkLabel(bot_row,text="150ms  ·  pad 10/30ms  ·  min clip 1000ms",
            text_color=MUTED,font=ctk.CTkFont("Segoe UI",9)).pack(side="left",expand=True)
        ctk.CTkLabel(bot_row,text="-20 dB",text_color=MUTED,
            font=ctk.CTkFont("Segoe UI",9)).pack(side="right")

        self._pill_btn(body,"✂️  Process & Save",lambda:self.run_silence(1),GREEN,"#26b87f")
        self._silence_log=self._tbox(body,100,edit=False)
        return outer

    def run_silence(self,step):
        if not self._silence_path:
            show_modal(self,"No File","Select an audio file first.",type_="warning"); return
        # Read slider on main thread
        tv = int(self._s1_thresh.get())
        out_path=filedialog.asksaveasfilename(
            defaultextension=".mp3",
            filetypes=[("MP3","*.mp3"),("WAV","*.wav")],
            initialfile=f"clean_step{step}_"+os.path.basename(self._silence_path))
        if not out_path: return
        self._silence_log.configure(state="normal")
        self._silence_log.delete("0.0","end")
        self._silence_log.configure(state="disabled")
        loading=LoadingOverlay(self,"Cutting Silence")
        result_box=[None]; error_box=[None]
        path=self._silence_path

        def worker():
            import traceback as tb
            import numpy as np
            try:
                import librosa, soundfile as sf
            except ImportError:
                error_box[0]="Run: pip install librosa soundfile numpy"; return
            try:
                audio, sr = librosa.load(path, sr=None, mono=True)
                orig_dur = len(audio)/sr
                lock = int(5.0 * sr)
                beginning = audio[:lock].copy()
                rest = audio[lock:].copy() if len(audio) > lock else np.array([])

                if len(rest) > 0:
                    def remove_silence(y, thresh_db, min_sil_ms, min_clip_ms, lead_ms, trail_ms):
                        thresh = 10**(thresh_db/20)
                        min_sil = int(min_sil_ms * sr / 1000)
                        min_clip = int(min_clip_ms * sr / 1000)
                        lead = int(lead_ms * sr / 1000)
                        trail = int(trail_ms * sr / 1000)
                        hop = int(0.005 * sr)
                        flen = int(0.03 * sr)
                        rms = librosa.feature.rms(y=y, frame_length=flen, hop_length=hop)[0]
                        silent = np.zeros(len(y), dtype=bool)
                        for i,r in enumerate(rms):
                            s=i*hop; e=min(s+hop,len(y))
                            if r < thresh: silent[s:e]=True
                        regions=[]
                        in_s=False; sc=0; rs=0
                        for i in range(len(silent)):
                            if not silent[i]:
                                if not in_s: rs=i; in_s=True
                                sc=0
                            else:
                                if in_s:
                                    sc+=1
                                    if sc>min_sil:
                                        re_=i-sc
                                        if (re_-rs)>=min_clip: regions.append((rs,re_))
                                        in_s=False; sc=0
                        if in_s:
                            re_=len(y)
                            if (re_-rs)>=min_clip: regions.append((rs,re_))
                        if not regions: return y
                        chunks=[]
                        for rs,re_ in regions:
                            s=max(0,rs-lead); e=min(len(y),re_+trail)
                            chunk=y[s:e].copy()
                            fl=min(lead,len(chunk)//4)
                            if fl>0:
                                chunk[:fl]*=np.linspace(0,1,fl)
                                chunk[-fl:]*=np.linspace(1,0,fl)
                            chunks.append(chunk)
                        return np.concatenate(chunks)

                    rest = remove_silence(rest, tv, 150, 1000, 10, 30)

                audio = np.concatenate([beginning, rest]) if len(rest)>0 else beginning
                new_dur = len(audio)/sr
                saved = orig_dur - new_dur

                import tempfile, subprocess
                ext = os.path.splitext(out_path)[1].lower()
                if ext==".mp3":
                    tmp_wav=tempfile.mktemp(suffix=".wav")
                    sf.write(tmp_wav, audio, sr)
                    ffmpeg=find_ffmpeg()
                    if ffmpeg:
                        subprocess.run([ffmpeg,"-y","-i",tmp_wav,"-b:a","320k",out_path],capture_output=True)
                        os.remove(tmp_wav)
                    else:
                        sf.write(out_path, audio, sr)
                else:
                    sf.write(out_path, audio, sr)

                result_box[0]=f"done:{orig_dur:.1f}s to {new_dur:.1f}s (saved {saved:.1f}s)"
            except Exception:
                error_box[0]=tb.format_exc()

        def check():
            val=result_box[0]; err=error_box[0]
            if err:
                loading.close()
                self._silence_log.configure(state="normal")
                self._silence_log.insert("end","Error: "+err)
                self._silence_log.configure(state="disabled")
                beep_error(); return
            if val and val.startswith("done:"):
                loading.close()
                self._silence_log.configure(state="normal")
                self._silence_log.insert("end",val[5:])
                self._silence_log.configure(state="disabled")
                return
            self.after(300,check)

        threading.Thread(target=worker,daemon=True).start()
        self.after(300,check)


    def _mk_settings(self):
        outer,body=self._page_wrap("⚙️","API Settings")
        self._api_entries={}
        for k,title,icon in [("elevenlabs","ElevenLabs","🎙"),("groq","Groq","🧠"),("minimax","Minimax","🔊")]:
            card=ctk.CTkFrame(body,corner_radius=20,fg_color=CARD,border_width=1,border_color=CARD3)
            card.pack(fill="x",pady=(0,12))
            inner=ctk.CTkFrame(card,fg_color="transparent"); inner.pack(fill="x",padx=22,pady=18)
            ctk.CTkLabel(inner,text=f"{icon}  {title}",text_color=TEXT,
                font=ctk.CTkFont("Segoe UI",12,"bold"),anchor="w").pack(anchor="w",pady=(0,10))
            e=ctk.CTkEntry(inner,height=46,corner_radius=23,border_width=1,
                border_color=CARD3,fg_color=CARD2,text_color=TEXT,
                font=ctk.CTkFont("Consolas",11),show="●",
                placeholder_text="Paste your key here...",placeholder_text_color=MUTED)
            e.pack(fill="x")
            if self.config_data.get(k): e.insert(0,self.config_data[k])
            self._api_entries[k]=e
        r=ctk.CTkFrame(body,fg_color="transparent"); r.pack(fill="x",pady=18)
        self._pill_btn(r,"✓  Save Settings",self._save_settings,ACC,ACC_H,"left",(0,10))
        self._pill_btn(r,"Test Status",lambda:show_status(self,self.config_data),DBTN,DBTN_H,"left")
        self._save_info=ctk.CTkLabel(body,text="",text_color=GREEN,
            font=ctk.CTkFont("Segoe UI",10),anchor="w")
        self._save_info.pack(anchor="w",pady=(4,28))
        return outer

    def _save_settings(self):
        for k,e in self._api_entries.items():
            self.config_data[k]=e.get().strip()
        save_config(self.config_data)
        self._save_info.configure(text="✓  Keys saved! Ready to use.")

def main():
    app=App(); app.withdraw()
    SplashWindow(on_done=lambda:app.show()).mainloop()

if __name__=="__main__":
    main()
