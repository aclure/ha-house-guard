![House Guard](docs/logo.png)

# House Guard for Home Assistant

Keeps watch over your house at night and while nobody is home. An AI looks at the camera pictures, the doors get checked and locked, and every watch ends with a written report. Everything is set up on its own **House Guard** page in the left menu. There are no files to edit.

![A House Guard report](docs/report.jpg)

## What it does

| | |
|---|---|
| **Night watch** | Every night between the hours you choose, also when you are home. |
| **Away watch** | Starts when everyone has left, day or night, and ends when someone is back. |
| **Cameras** | When a sensor goes off, an AI looks at the picture and rates it: no threat, low, medium or high. Indoor cameras can be watched only when nobody is home. |
| **Alerts** | Medium and high go to your phone with the picture. High also sounds on a silenced phone, if the phone allows it, and can turn on lights. |
| **Doors** | Checked at the start of a watch and on every round after that. Unlocked doors are locked, and you hear about one that won't lock. |
| **Reports** | What was seen, how the doors were and what needs a look, with a summary written by the AI. |
| **History** | Everything that was seen, with pictures, for as many days as you choose. |

You can switch each part off, and leave out whatever you don't have.
## Install

You need Home Assistant 2025.8 or newer.

**With the Marketplace** (recent Home Assistant)

The Marketplace is HACS, now built into Home Assistant.

1. Go to **Settings > Marketplace** and choose **Add from link**. If you don't see Marketplace in Settings, use the HACS steps below.
2. Paste `https://github.com/aclure/ha-house-guard` and choose **Add**. The first time, Home Assistant asks you to connect a GitHub account: it shows a code to enter on GitHub.
3. Open **House Guard** in the list and choose **Install**.
4. Choose **Restart Home Assistant**.

**With HACS** (older Home Assistant)

1. Open HACS, then the three-dot menu, then **Custom repositories**.
2. Paste `https://github.com/aclure/ha-house-guard`, choose the type **Integration**, and add it.
3. Find **House Guard** and download it.
4. Restart Home Assistant.

**By hand:** copy the folder `custom_components/house_guard` into the `custom_components` folder next to your `configuration.yaml`, then restart Home Assistant.

**Then add it:** go to **Settings > Devices & services > Add integration** and choose **House Guard**. The page appears in the left menu for administrators.

## Set it up

1. Open **House Guard** in the left menu and choose the **Settings** tab.
2. **Night watch:** choose the hours.
3. **Away watch:** choose the people who live there. They need a phone or tracker that Home Assistant uses to know they are home. Turn on **All cameras** to watch every camera while nobody is home, also those you don't check in the next step, and check the ones to leave out.
4. **Cameras:** all your cameras are listed. Check the ones to watch. Below a checked camera you can write a hint for the AI. Its own motion or person sensors are chosen for you. Open **Name, sensors and test** to change them, to give the camera a name you will recognize in a report, or to watch it only when nobody is home.
5. **AI that checks the pictures:** see [Choose an AI](#choose-an-ai).
6. **Doors** and **Alerts:** choose your locks and the phones to alert.
7. Press **Save**, then use **Test this camera** on each camera.

House Guard is on as soon as you install it. The switch at the top turns everything off.

### Give the AI a hint

Every checked camera has a **Hint for the AI**. It makes a big difference. Say what the camera looks at and what is always there, in plain words:

> This camera looks over the driveway. The blue pickup truck and the trailer are ours. The road behind the hedge is public. The bright spot on the right is glare.

Change the hint and choose **Test this camera** again until the answer is right. A test isn't kept and doesn't alert anyone.

### Keep false alarms down

- Use a camera's *person* sensor instead of its *motion* sensor, if it has one.
- **Stay quiet after someone comes or goes** stops alerts about yourself. High threats are always sent.
- The report counts the false alarms of each camera, and says when one has too many.

## Reports

A report is written at the end of every watch:

- **Night report:** when the night watch ends.
- **Away report:** 5 minutes after someone is home again. Going back out within those 5 minutes continues the same watch.
- **Vacation report:** the same, for a watch that ran while your vacation switch was on.

Each report has the summary, what needs a look, totals by rating and by camera, every event with its picture and what set it off, the doors, and a status: doors, cameras, who is home and whether the AI answers.

The lists and counts come straight from what House Guard recorded. The AI only writes the headline and the summary. If no AI answers, you still get the full report, with a simple count instead of the summary.

The headline is sent to your phones, if you want. To see one right away, choose **Report on the last 12 hours** on the **Reports** tab.

### Where everything is stored

House Guard makes its own database, the file `house_guard.db` next to your `configuration.yaml`. There is nothing to install. It holds the events, the pictures, the door checks and the reports. It is separate from Home Assistant's history, and it is part of your Home Assistant backups.

Events and pictures are deleted after 30 days, or the number of days you choose. Reports stay until you delete them. Many cameras make many pictures: lower the number of days if the file gets too big.

## Choose an AI

House Guard uses AI for two things:

| | What it gets | Choose it under |
|---|---|---|
| **Check the pictures** | One camera picture at a time, with your hint | **AI that checks the pictures** |
| **Write the report** | Only text: times, camera names and what was seen | **Reports**. If you leave it empty, the picture AI does it |

Both can run at home or online:

| | Local AI (Ollama) | Online AI (Claude) |
|---|---|---|
| **Your pictures** | Stay at home | Are sent to Anthropic |
| **Cost** | None, but needs a fairly powerful computer that is always on | You pay Anthropic for what you use |
| **Without internet** | Keeps working | Stops working |

You can choose a **Backup AI** too, for example an online one behind a local one. It is used when the main one doesn't answer. If neither answers, you get the alert with the picture anyway. Without any AI, you are alerted about all movement.
### Local: Ollama

**1. Pick a model.** It must be one that can see pictures. A bigger model makes fewer mistakes but needs a better computer.

| Model | Download | Good for |
|---|---|---|
| `gemma3:4b` | 3.4 GB | A graphics card with 6 GB of memory or more |
| `gemma3:12b` | 8.2 GB | A graphics card with 12 GB of memory or more |
| `qwen3-vl:8b` | 6.2 GB | A graphics card with 10 GB of memory or more |

The graphics card sizes are rough guides. Without a graphics card a model still works, but one picture can take minutes. More choices: [models that can see pictures](https://ollama.com/search?c=vision).

**2. Install Ollama** from [ollama.com/download](https://ollama.com/download) on a computer that is always on.

**3. Download the model.** Open a terminal (PowerShell on Windows) on that computer and type:

```
ollama pull gemma3:4b
```

To try it, type `ollama run gemma3:4b "Say hello"`. You should get an answer.

**4. Let Home Assistant reach it.** Ollama only listens to its own computer at first. Set `OLLAMA_HOST` to `0.0.0.0:11434`:

- **Windows:** quit Ollama from the taskbar. Open Settings, search for *environment variables*, choose **Edit environment variables for your account**, add `OLLAMA_HOST` with the value `0.0.0.0:11434`, and start Ollama again. If Windows asks about the firewall, allow private networks only.
- **Mac:** run `launchctl setenv OLLAMA_HOST "0.0.0.0:11434"` in Terminal, then restart Ollama.
- **Linux:** run `sudo systemctl edit ollama.service`, add the two lines below, save, then run `sudo systemctl daemon-reload` and `sudo systemctl restart ollama`.

  ```ini
  [Service]
  Environment="OLLAMA_HOST=0.0.0.0:11434"
  ```

Ollama has no password, so never open this port to the internet. To check it, open `http://<address of that computer>:11434` in a browser on another device. It should say *Ollama is running*.

**5. Add it to Home Assistant.** Go to **Settings > Devices & services > Add integration**, search for **Ollama**, and enter that same address.

**6. Add an AI task.** On the Ollama page there, choose **Add AI task** and pick your model. Don't keep the model that is filled in: it can't see pictures.

**7. Choose it in House Guard** under **AI that checks the pictures**, and press **Save**. Then choose **Test this camera** to see what it says. The first picture takes longest, because the model has to load.

### Online: Claude

1. Sign in or sign up at the [Anthropic console](https://console.anthropic.com). This is separate from a Claude.ai subscription.
2. Add a way to pay on the [plans page](https://console.anthropic.com/settings/plans).
3. Create a key on the [API keys page](https://console.anthropic.com/settings/keys). Keep it secret, like a password.
4. In Home Assistant, go to **Settings > Devices & services > Add integration**, search for **Anthropic**, and paste the key.
5. Open **House Guard**, choose the Claude AI task under **AI that checks the pictures**, and press **Save**. If none is listed, choose **Add AI task** on the Anthropic page first.

Every picture that is checked costs a little. Busy cameras add up, so watch the [cost page](https://console.anthropic.com/settings/cost) at first, and raise **Pause between checks of the same camera** if needed.

Other AIs that make an *AI task* in Home Assistant and accept pictures, such as Google Gemini or OpenAI, can be chosen the same way.

## Together with House Sitter

[House Sitter](https://github.com/aclure/ha-house-sitter) makes an empty house look lived in. House Guard watches it. They work well together:

1. In House Guard, under **Away watch**, choose the House Sitter switch at **Also on while this is on**.
2. On the House Sitter page, turn off **Cameras**, so you don't hear everything twice.

Doors need no change. While House Sitter is on, it locks the doors on its own list and House Guard leaves those alone. When House Sitter is off, House Guard locks them all.

## For dashboards and automations

| | |
|---|---|
| `switch.house_guard` | Turns House Guard on and off |
| `sensor.house_guard_watch` | `off`, `standby`, `night`, `away` or `vacation` |
| `sensor.house_guard_last_report` | When the last report was written. The attributes hold its title, headline, summary, events and alerts |

Every alert also fires the event `house_guard_alert`, with `camera`, `camera_entity`, `level`, `found`, `summary` and `image`. An alert without an answer from an AI has the level `unchecked`. This automation sounds a siren for a high threat:

```yaml
triggers:
  - trigger: event
    event_type: house_guard_alert
    event_data:
      level: high
actions:
  - action: siren.turn_on
    target:
      entity_id: siren.hallway
```

## Good to know

- **It locks doors at night while you are home,** at the start of the watch and on every round. If you step outside without a key or phone, you can be locked out. Add a door sensor to leave an open door alone.
- **Critical alerts** need your permission: on an iPhone, allow **Critical Alerts** for the Home Assistant app.
- **An AI makes mistakes,** in both directions. Look at the picture yourself.
- **Where pictures go:** they stay in your own Home Assistant, except that each one is sent to the AI you choose. See [Choose an AI](#choose-an-ai).
- **Who can see them:** the House Guard page is for administrators. Other people with a login to your Home Assistant can open a picture if they have its link.

This helps, but it is not an alarm system. Don't rely on it as your only protection.

## Something doesn't work

- **No page in the menu:** only administrators see it. Check that the integration was added, then reload the page.
- **No away watch:** Home Assistant must know where every person is. A person that shows *unknown* keeps the watch from starting.
- **A camera is never checked:** look at **Recent activity** on the page, and check that you chose that camera's own sensors.
- **More detail:** turn on debug logging under **Settings > Devices & services > House Guard**.

## Remove it

1. Go to **Settings > Devices & services > House Guard**, open the three-dot menu and choose **Delete**.
2. Remove **House Guard** in the Marketplace or HACS, or delete the folder `custom_components/house_guard`, then restart Home Assistant.
3. Delete `house_guard.db` next to your `configuration.yaml` to remove all pictures and reports.

## License

[MIT](LICENSE)
