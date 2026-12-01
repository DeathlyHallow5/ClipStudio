import subprocess
from pathlib import Path

def insert_banner(video,image,at,hold,width,fps):
    # Snap edit points to whole frames. Split both streams on the same boundary.
    t=round(at*fps)/fps
    d=round(hold*fps)/fps
    h=width*16//9
    graph=(f'[0:v]fps={fps},split[v0][v1];[v0]trim=end={t},setpts=PTS-STARTPTS[p];'
           f'[v1]trim=start={t},setpts=PTS-STARTPTS,split[m][post];'
           f'[m]trim=end_frame=1,loop=loop={round(d*fps)-1}:size=1:start=0,setpts=N/({fps}*TB)[still];'
           f'[1:v]scale={width*9//10}:{h//3}:force_original_aspect_ratio=decrease[logo];'
           f'[still][logo]overlay=(W-w)/2:H*0.07[ad];[p][ad][post]concat=n=3:v=1:a=0[v];'
           f'[0:a]aresample=48000,asplit[a0][a1];[a0]atrim=end={t},asetpts=PTS-STARTPTS[pre];'
           f'[a1]atrim=start={t},asetpts=PTS-STARTPTS,adelay={round(d*1000)}:all=1[after];'
           '[pre][after]concat=n=2:v=0:a=1[a]')
    output=video.with_name('banner.mp4')
    subprocess.run(['ffmpeg','-loglevel','error','-y','-i',str(video),'-i',str(image),
                    '-filter_complex_threads','1','-filter_complex',graph,'-map','[v]','-map','[a]',
                    '-c:v','libx264','-preset','veryfast','-crf','20','-pix_fmt','yuv420p',
                    '-c:a','aac','-b:a','160k','-movflags','+faststart',str(output)],check=True)
    output.replace(video)



def add_banner(clip,banner,out,at_ratio=.5,hold=3.0,fps=30):
    import shutil
    duration=float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',clip]))
    path=Path(out)
    shutil.copyfile(clip,path)
    try:
        insert_banner(path,banner,duration*at_ratio,hold,1080,fps)
    except Exception:
        path.unlink(missing_ok=True)
        raise
