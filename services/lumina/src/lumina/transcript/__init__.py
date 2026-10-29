"""What was said, as timed text: lines and words, the cleanup that throws away what a speech
engine invented, and where in the sound speech actually is.

Its own package because both sides of the AI layer need it: the transcription engines in
`platform.ai.vendors` build these lines, and the stages in `execution` lay them out. Kept in
`execution` it made the platform layer depend on the execution layer.
"""
