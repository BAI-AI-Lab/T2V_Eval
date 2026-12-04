# Claude judge: instructions given to each subagent

In each of the two passes, 8 Claude Opus 5.5 subagents (Claude Code background agents, not judge.py's API client)
got the text below with their own list of blinded folders: pass A 3–5 folders of one model (`groups.json`), pass B
4 folders, 2 per model (`groups2.json`). `<B>` is the local copy of `blind/` (pass A) or `blind2/` (pass B); pass B
also says "nothing outside these folders".

> You are the judge in a video-generation evaluation. You replace an API judge model, so follow its protocol exactly.
> Work only inside B=`<B>` and only on these video folders, in this order: … Do not open any other folder or file on
> the machine (no other videos, no repository, no website), and do not try to find out which model made a video.
>
> For each folder $B/<code>/ do, in order:
> 1. Read task.json. Its "system" text is your instruction as the inspector, and "user_texts" describes what you are
>    shown. Then view the images: input.jpg first if task.json has "image": true (the picture the video was generated
>    from; it is NOT a frame), then f00.jpg … f15.jpg (frame 0 … frame 15, evenly spaced from first to last frame).
>    Look at every frame.
> 2. For EACH call in "calls_without_prompt": answer its "question" as the inspector would, following the system text
>    strictly: answer "yes" only when the statement is clearly true in the frames; when false, not visible, or unsure,
>    "no"; a statement starting with "When …" is conditional and is "yes" if that situation never occurs. Event items:
>    give the first frame index where the event is clearly happening, or -1. Count items: the largest number clearly
>    visible at the same time (do not assume the number a prompt might want). Write ONE JSON object in exactly the
>    format the question asks for (keys "answers" / "events" / "counts", every item id present, "frames" as a list of
>    indices, "why" at most 20 words) to $B/<code>/replies/<dim>.json, where <dim> is the call's "dim". The file must
>    contain only that JSON.
> 3. Only after all those files are written, read task_prompt_calls.json (these calls also show the generation prompt)
>    and answer and write each of them the same way to $B/<code>/replies/<dim>.json.
>
> Judge each video on its own; be equally strict on every video; do not change earlier answers after seeing later
> calls. Create the replies/ folders as needed.

`task.json` holds judge.py's own system text (`judge.SYSTEM`), the text parts of the user message
(`judge.prefix_messages`) and the per-dimension questions (`judge.question`), exactly as the DeepSeek judge would get
them; the images are the frames `judge.sample_frames` sends.
