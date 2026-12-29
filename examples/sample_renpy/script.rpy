define m = Character("Madoka")
define p = Character("Player")

init python:
    score = 0

label start:
    # Opening narration
    "The rain tapped steadily against the classroom window."
    m "おはよう、[player_name]。今日も早いね。"
    m "Are you \"ready\" for the club meeting?" with dissolve

    menu:
        "Join her right away":
            p "Yeah, let's head over."
        "Finish notes first":
            p "Give me five minutes."

    return
