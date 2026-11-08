"""A small local window onto `gradusomr.collection`: propose the split of a
print, review it on its page map (click a system to start or join a piece),
proofread it system by system beside the print (accept or correct, see
`gradusomr.review`), build the MEI, check it with Gradus and import it.

    python -m gradusomr.gui [--port 8770] [--no-browser]

A web page served on 127.0.0.1 only, standard library only. The long steps
(reading a print, building, the Gradus import) run as the same command-line
tools, one at a time, their output shown as they go. The review compiles and
engraves in this process (Gradus's text2music, Verovio), a system at a time.
"""
