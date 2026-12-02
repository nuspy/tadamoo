"""The wake phrase ("Hey Shan"): a phrase that opens a voice session by itself, the way a phone answers "Hey Google".

Listening is a cascade, so that the costly parts run only when they may be needed: the level of the sound (free), then Silero's voice detection
(only while there is sound), then a small network that says whether the last 1.28 s are the phrase (only while there is voice), then, when the
person asks for it, a check that the voice is the owner's (only after a hit). The network reads openWakeWord's audio features
(melspectrogram.onnx and embedding_model.onnx, Apache 2.0, installed as the `wake` voice model) and is trained here, on the person's own
recordings of the phrase, with synthetic voices added only when the person asks for it.

    features.py  the two feature models: mel frames, then one 96-number embedding every 80 ms
    head.py      the small network on the last 16 embeddings, in numpy
    store.py     the recordings and the trained network of a phrase, in the user data folder
    train.py     recordings, augmented, turned into examples and the network trained
    listener.py  the microphone, the cascade and what a hit opens
"""
