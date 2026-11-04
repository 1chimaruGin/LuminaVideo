/**
 * The editor, in the new frame: the task's bar over the words, the picture, the tools and the
 * timeline. The editing itself — timing, cuts, undo, playback, layers — is the tested code in
 * `app/screens/captions`; this page gives it the new look (`editor.css`) and none of the old
 * shell's sheets.
 */
import '../../ui/legacy.css'
import '../make/make.css'
import './editor.css'

export { Captions as Editor } from '../../app/screens/Captions'
