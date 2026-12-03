# Submitting to the community device library (optional)

Community device library: `https://github.com/sayuriovo/battery-device-library`. Once a definition is merged, anyone can
use it by clicking "Check for updates" in BatterySenti's settings, without waiting for a new BatterySenti release. The
library holds data only (definitions plus the few evidence frames). Every PR is checked automatically and then reviewed by
a person.

## Before submitting

- `adapt.py test-read` agrees with the level the official driver shows. **Don't submit anything unverified.**
- BatterySenti doesn't support the device yet (`hid-list` doesn't say `in_devices_json`).
- The user has a GitHub account and is fine with their GitHub username being public (it goes into `author`).
- The user agrees to release it under the device library's license (LICENSE in that repository).

## Step 1: fork the library and download it

1. Open `https://github.com/sayuriovo/battery-device-library`, click **Fork** (top right), then **Create fork**.
2. Open a terminal in the folder **that contains** the BatterySenti source folder and run (replace `YOUR_NAME` with the
   GitHub username):
   ```
   git clone https://github.com/YOUR_NAME/battery-device-library.git
   ```

## Step 2: export and check

From the BatterySenti source folder (you run it; Claude Code asks the user for permission):

```
python .claude/skills/battery-adapt/scripts/adapt.py export --vidpid VID:PID --library ..\battery-device-library --author GITHUB_NAME --id DEVICE_ID --notes "model, firmware version, vendor software name and version"
```

- `--id`: the name in the library: lowercase letters, digits and underscores, 3 to 64 characters, e.g.
  `vaxee_np01s_v3_8k`. Defaults to `learned_vid_pid`.
- It does three things: copies the definition and evidence into the library with `tools/make_library.py` (evidence keeps
  only the frames the definition references), rebuilds `library.json`, and runs the library's own
  `tools/check_library.py`.
- Continue only if `ok` is true. If it is false, read the `check_library` part. **Never** hand-edit files in `devices/`
  or `captures/` to make the check pass; if something is wrong, `save` again in BatterySenti and export again.

## Step 3: open the PR

1. In the library folder run:
   ```
   cd ..\battery-device-library
   git status
   ```
   Only `devices/`, `captures/` and `library.json` should have changed. If anything else changed, stop and look.
2. Commit and push:
   ```
   git checkout -b add-DEVICE_ID
   git add devices captures library.json
   git commit -m "Add MODEL"
   git push -u origin add-DEVICE_ID
   ```
3. Open the user's fork on GitHub; a **Compare & pull request** button appears. Click it.
4. Use `pr_body_draft` from the `export` output as the description. Fill in the "(fill in)" parts with the user (vendor
   software and version, connection). The boxes "BatterySenti read the correct level with this definition on my PC" and
   "I agree to release this under the repository license" are for the user to tick after confirming.
5. Click **Create pull request**. The automatic check runs, then a maintainer reviews and merges.

## Never submit

- Raw captures (`.pcap` / `.pcapng`), `.summary.txt`, or untrimmed `.extracted.csv`.
- Any command that changes device settings (lighting, DPI, polling rate, buttons, firmware). adapt.py finds the command
  the driver used to read the level, and the maintainer checks it again in review.
