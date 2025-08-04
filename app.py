import os
import streamlit as st
import re
import yt_dlp
from moviepy.editor import VideoFileClip, TextClip, CompositeVideoClip
import whisper
import tempfile

def sanitize_filename(filename):
    """Removes characters that are invalid for file names."""
    return re.sub(r'[\\/*?:"<>|]', "", filename)

def download_video(url, output_path='.'):
    """
    Downloads a YouTube video using yt-dlp with a postprocessor hook to reliably get the final filename.
    """
    try:
        st.info(f"Connecting to YouTube and preparing download...")

        # A dictionary to hold the filename captured by the hook
        hook_data = {'filename': ''}

        def postprocessor_hook(d):
            """The hook yt-dlp will call after post-processing (e.g., merging)."""
            if d['status'] == 'finished' and d['postprocessor'] == 'Merger':
                # 'info_dict' contains the final path after merging
                final_path = d['info_dict'].get('filepath')
                if final_path:
                    hook_data['filename'] = final_path
                    st.info(f"Merge finished. Final file: {os.path.basename(final_path)}")

        # First, get the title for the output template
        with yt_dlp.YoutubeDL({'quiet': True, 'noplaylist': True}) as ydl:
            info_dict = ydl.extract_info(url, download=False)
            sanitized_title = sanitize_filename(info_dict.get('title', 'video'))

        # Now, set the final download options, including the postprocessor hook
        ydl_opts = {
            'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
            'outtmpl': os.path.join(output_path, f'{sanitized_title}.%(ext)s'),
            'noplaylist': True,
            'postprocessor_hooks': [postprocessor_hook], # Use the correct hook here
        }

        st.info(f"Downloading '{sanitized_title}'...")
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])

        # The filename is now in our hook_data dictionary
        final_filename = hook_data.get('filename')

        if not final_filename or not os.path.exists(final_filename):
            st.error("Download process finished, but could not find the final file. This may be a network or permissions issue.")
            return None

        st.success("Download and file verification complete!")
        return final_filename

    except Exception as e:
        st.error(f"An error occurred during download with yt-dlp: {e}")
        return None

@st.cache_resource
def load_whisper_model():
    """Loads the Whisper model and caches it."""
    st.info("Loading speech-to-text model (one-time download)...")
    model = whisper.load_model("base")
    st.info("Speech-to-text model loaded.")
    return model

def generate_subtitles(video_clip, status_text):
    """Generates subtitles from a video clip using Whisper."""
    try:
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=True) as temp_audio_file:
            status_text.text("Extracting audio for transcription...")
            video_clip.audio.write_audiofile(temp_audio_file.name, codec='mp3', logger=None)
            
            model = load_whisper_model()
            status_text.text("Transcribing audio... (this can take a moment)")
            result = model.transcribe(temp_audio_file.name, fp16=False)

        status_text.text("Creating subtitle clips...")
        for segment in result['segments']:
            start_time = segment['start']
            end_time = segment['end']
            duration = end_time - start_time
            text = segment['text'].strip().upper()

            txt_clip = (TextClip(text,
                                 fontsize=30,
                                 color='white',
                                 font='Arial-Bold',
                                 stroke_color='black',
                                 stroke_width=1.5,
                                 size=(video_clip.w * 0.8, None),
                                 method='caption')
                        .set_position(('center', 'bottom'))
                        .set_duration(duration)
                        .set_start(start_time))
            
            yield txt_clip

    except Exception as e:
        st.warning(f"Could not generate subtitles: {e}")
        return

def clip_and_process_video(video_path, clip_duration=60, add_subs=False, output_folder='clips'):
    """Clips a video, resizes it, and optionally adds subtitles."""
    if not os.path.exists(video_path):
        st.error(f"MoviePy Error: The file '{os.path.basename(video_path)}' could not be found! Please check the download process.")
        return []

    if not os.path.exists(output_folder):
        os.makedirs(output_folder)

    final_clip_paths = []
    try:
        st.info(f"Loading video for clipping: {os.path.basename(video_path)}")
        with VideoFileClip(video_path) as video:
            duration = video.duration
            num_clips = int(duration // clip_duration)
            if num_clips == 0 and duration > 0:
                num_clips = 1

            st.info(f"This video will be split into {num_clips} clip(s).")

            for i in range(num_clips):
                start_time = i * clip_duration
                end_time = start_time + clip_duration
                if end_time > duration:
                    end_time = duration

                status_text = st.empty()
                status_text.text(f"Processing clip #{i + 1} from {start_time:.2f}s to {end_time:.2f}s...")

                subclip = video.subclip(start_time, end_time)
                
                target_width = 1920
                target_height = 1080
                resized_clip = subclip.resize(newsize=(target_width, target_height))
                
                clips_to_compose = [resized_clip]
                if add_subs:
                    subtitle_clips = list(generate_subtitles(resized_clip, status_text))
                    if subtitle_clips:
                        clips_to_compose.extend(subtitle_clips)

                final_video = CompositeVideoClip(clips_to_compose)
                
                base_filename = os.path.splitext(os.path.basename(video_path))[0]
                output_filename = os.path.join(output_folder, f"{base_filename}_clip_{i + 1}.mp4")

                status_text.text(f"Rendering final video for clip #{i+1}...")
                final_video.write_videofile(output_filename, codec="libx264", audio_codec="aac", logger=None)
                
                resized_clip.close()
                subclip.close()
                final_video.close()
                
                status_text.success(f"Clip #{i + 1} created successfully!")
                final_clip_paths.append(output_filename)

    except Exception as e:
        st.error(f"An error occurred during clipping and processing: {e}")
        return []
    
    return final_clip_paths

# --- Streamlit App UI ---
st.set_page_config(page_title="YouTube Video Clipper", layout="centered")

st.title("🎬 YouTube Video Clipper")
st.markdown("Paste a YouTube URL, and this app will cut it into 1-minute, 16:9 clips. You can also add automatic subtitles.")

if 'clip_paths' not in st.session_state:
    st.session_state.clip_paths = []

youtube_url = st.text_input("Enter YouTube URL:")
add_subtitles = st.checkbox("Add Automatic Subtitles (may take longer)")

if st.button("Generate Clips"):
    if youtube_url:
        st.session_state.clip_paths = []
        with st.spinner('Processing... This may take several minutes, especially with subtitles.'):
            downloaded_video_path = download_video(youtube_url)

            if downloaded_video_path:
                generated_clips = clip_and_process_video(downloaded_video_path, add_subs=add_subtitles)
                st.session_state.clip_paths = generated_clips
                
                try:
                    st.info(f"Cleaning up original file: {os.path.basename(downloaded_video_path)}")
                    os.remove(downloaded_video_path)
                    st.info("Cleanup complete.")
                except Exception as e:
                    st.warning(f"Could not delete original file '{os.path.basename(downloaded_video_path)}'. It might be in use. You may need to delete it manually. Error: {e}")

    else:
        st.warning("Please enter a YouTube URL.")

if st.session_state.clip_paths:
    st.header("Your Clips Are Ready!")
    st.markdown("Click the buttons below to download your video clips.")
    
    for clip_path in st.session_state.clip_paths:
        with open(clip_path, "rb") as file:
            st.download_button(
                label=f"Download {os.path.basename(clip_path)}",
                data=file,
                file_name=os.path.basename(clip_path),
                mime="video/mp4"
            )

st.markdown("---")
st.markdown("Developed with ❤️ using Python and Streamlit.")
