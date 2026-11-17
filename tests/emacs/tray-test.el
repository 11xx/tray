;;; tray-test.el --- Tests for tray.el -*- lexical-binding: t; -*-

;;; Commentary:

;; ERT tests run against `stub-tray', which logs each invocation and
;; answers from the fixtures beside it.

;;; Code:

(require 'ert)
(require 'cl-lib)
(require 'tray)

(defconst tray-test--dir
  (file-name-directory (or load-file-name buffer-file-name))
  "Directory holding the stub program and its fixtures.")

(defvar tray-test--log-file nil
  "File the stub appends its invocations to.")

(defmacro tray-test--with-stub (env &rest body)
  "Run BODY with `tray-program' set to the stub and ENV added to the environment.
ENV is a list of \"NAME=VALUE\" strings.  The list starts sorted by
state, its stored sort kept in a directory of the run's own.  Capture
and list buffers are killed afterwards."
  (declare (indent 1))
  `(let* ((tray-test--log-file (make-temp-file "tray-stub-log"))
          (process-environment
           (append (list (concat "TRAY_STUB_LOG=" tray-test--log-file))
                   ,env
                   process-environment))
          (multisession-directory (make-temp-file "tray-multisession" t))
          (tray-program (expand-file-name "stub-tray" tray-test--dir))
          (tray-arc-program (expand-file-name "stub-arc" tray-test--dir)))
     (setf (multisession-value tray-list--sort) (list "State"))
     (unwind-protect
         (progn ,@body)
       (dolist (buffer (buffer-list))
         (when (or (member (buffer-name buffer)
                           (list tray-capture-buffer-name tray-list-buffer-name))
                   (string-prefix-p "*tray: " (buffer-name buffer))
                   (string-prefix-p "*arc: " (buffer-name buffer)))
           (kill-buffer buffer)))
       (delete-directory multisession-directory t)
       (delete-file tray-test--log-file))))

(defun tray-test--log ()
  "Return the stub's logged invocations, oldest first, as alists."
  (with-temp-buffer
    (insert-file-contents tray-test--log-file)
    (mapcar (lambda (line)
              (json-parse-string line :object-type 'alist :array-type 'list))
            (split-string (buffer-string) "\n" t))))

(defun tray-test--calls (command)
  "Return the logged invocations whose first argument is COMMAND."
  (seq-filter (lambda (call) (equal (car (alist-get 'argv call)) command))
              (tray-test--log)))

(defun tray-test--key (keys)
  "Run the command bound to KEYS in the current buffer."
  (call-interactively (key-binding (kbd keys))))

(defun tray-test--render (format)
  "Render the mode line FORMAT built from strings, lists and `:eval' forms.
Batch Emacs renders every mode line as an empty string, so the tests
render the constructs tray uses themselves."
  (pcase format
    ((pred stringp) (string-replace "%%" "%" format))
    (`(:eval ,form) (tray-test--render (eval form t)))
    ((pred listp) (mapconcat #'tray-test--render format ""))
    (_ "")))

(defmacro tray-test--with-messages (&rest body)
  "Run BODY and return the messages it shows, oldest first."
  (declare (indent 0))
  `(let ((shown nil))
     (cl-letf (((symbol-function 'message)
                (lambda (format &rest args)
                  (when format
                    (push (apply #'format-message format args) shown)))))
       ,@body)
     (nreverse shown)))

(defmacro tray-test--with-frame-name (name &rest body)
  "Run BODY as if the capture frame were named NAME.
Return the list of frames `delete-frame' was asked to delete."
  (declare (indent 1))
  `(let ((deleted nil)
         (original (symbol-function 'frame-parameter)))
     (cl-letf (((symbol-function 'frame-parameter)
                (lambda (frame parameter)
                  (if (eq parameter 'name)
                      ,name
                    (funcall original frame parameter))))
               ((symbol-function 'delete-frame)
                (lambda (&optional frame _force)
                  (push (or frame (selected-frame)) deleted))))
       ,@body)
     deleted))

;;;; Capture

(ert-deftest tray-test-send-exact-text-and-hint ()
  "C-c C-c sends the exact buffer text on stdin, with the hint as an option.
Rejects capture that trims trailing text or newlines, and a hint sent
as part of the text or after the options."
  (tray-test--with-stub nil
    (tray-capture)
    (insert "Call the plumber\n\n  about the boiler  \n")
    (cl-letf (((symbol-function 'completing-read)
               (lambda (&rest _) "arc")))
      (tray-test--key "C-c C-h"))
    (should (equal (tray-test--with-messages (tray-test--key "C-c C-c"))
                   '("Tray: 20261108T101500Z-ab12")))
    (let ((add (car (tray-test--calls "add"))))
      (should (equal (alist-get 'argv add)
                     '("add" "--source" "emacs" "--hint" "arc")))
      (should (equal (alist-get 'stdin add)
                     "Call the plumber\n\n  about the boiler  \n")))
    (should-not (get-buffer tray-capture-buffer-name))))

(ert-deftest tray-test-send-without-hint ()
  "Without a hint, C-c C-c passes no --hint option.
Rejects an empty or placeholder hint reaching the program."
  (tray-test--with-stub nil
    (tray-capture)
    (insert "Plain note")
    (tray-test--key "C-c C-c")
    (should (equal (alist-get 'argv (car (tray-test--calls "add")))
                   '("add" "--source" "emacs")))))

(ert-deftest tray-test-attach-sends-the-files ()
  "C-c C-a attaches files, named in the header line, and C-c C-c sends
each as an --attach option, even with no text; a prefix argument clears
them.  Rejects attachments lost on send, and a note of files alone
refused as empty."
  (tray-test--with-stub nil
    (let ((photo (expand-file-name "fixtures/photo.png" tray-test--dir))
          (missing (expand-file-name "fixtures/no-such-file.png" tray-test--dir)))
      (tray-capture)
      (cl-letf (((symbol-function 'read-file-name) (lambda (&rest _) photo)))
        (tray-test--key "C-c C-a")
        (tray-test--key "C-c C-a"))
      (should (string-match-p "attached: photo.png, photo.png"
                              (tray-test--render header-line-format)))
      (should (string-match-p "C-c C-a attach"
                              (tray-test--render header-line-format)))
      (let ((current-prefix-arg '(4)))
        (call-interactively #'tray-capture-attach))
      (should (string-match-p "nothing attached"
                              (tray-test--render header-line-format)))
      (should-error (tray-capture-attach missing) :type 'user-error)
      (cl-letf (((symbol-function 'read-file-name) (lambda (&rest _) photo)))
        (tray-test--key "C-c C-a"))
      (tray-test--key "C-c C-c")
      (let ((add (car (tray-test--calls "add"))))
        (should (equal (alist-get 'argv add)
                       (list "add" "--source" "emacs" "--attach" photo)))
        (should (equal (alist-get 'stdin add) "")))
      (should-not (get-buffer tray-capture-buffer-name)))))

(ert-deftest tray-test-abort-sends-nothing ()
  "C-c C-k kills the capture buffer and never calls `tray add'.
Rejects sending the text on abort."
  (tray-test--with-stub nil
    (tray-capture)
    (insert "Not meant to be kept\n")
    (tray-test--key "C-c C-k")
    (should-not (get-buffer tray-capture-buffer-name))
    (should-not (tray-test--calls "add"))))

(ert-deftest tray-test-blank-text-is-not-sent ()
  "Whitespace-only text is refused without calling `tray add'.
Rejects creating empty items and discarding the buffer on refusal."
  (tray-test--with-stub nil
    (tray-capture)
    (insert "  \n\t\n")
    (tray-test--key "C-c C-c")
    (should-not (tray-test--calls "add"))
    (should (get-buffer tray-capture-buffer-name))))

(ert-deftest tray-test-failed-send-keeps-text ()
  "A failing `tray add' signals its stderr and keeps the buffer and text.
Rejects losing the person's text when the program fails."
  (tray-test--with-stub '("TRAY_STUB_FAIL=add")
    (tray-capture)
    (insert "Precious thought\n")
    (let ((err (should-error (tray-test--key "C-c C-c") :type 'user-error)))
      (should (string-match-p "tray: add failed" (cadr err))))
    (should (tray-test--calls "add"))
    (let ((buffer (get-buffer tray-capture-buffer-name)))
      (should buffer)
      (should (equal (with-current-buffer buffer (buffer-string))
                     "Precious thought\n")))))

(ert-deftest tray-test-frame-deleted-only-when-named ()
  "Finishing deletes the frame only when it is named \"tray-capture\".
Rejects deleting the person's ordinary frame, and leaving a dedicated
capture frame open."
  (tray-test--with-stub nil
    (let ((frame (selected-frame)))
      (should (equal (tray-test--with-frame-name "tray-capture"
                       (tray-capture)
                       (insert "Send me")
                       (tray-test--key "C-c C-c"))
                     (list frame)))
      (should (equal (tray-test--with-frame-name "tray-capture"
                       (tray-capture)
                       (insert "Abort me")
                       (tray-test--key "C-c C-k"))
                     (list frame)))
      (should-not (tray-test--with-frame-name "F1"
                    (tray-capture)
                    (insert "Send me too")
                    (tray-test--key "C-c C-c")))
      (should-not (tray-test--with-frame-name "F1"
                    (tray-capture)
                    (tray-test--key "C-c C-k"))))))

(ert-deftest tray-test-hint-completion ()
  "C-c C-h completes over the labels `tray hints' lists and accepts any text.
Rejects completing over the configuration's seed rather than the list the
phone edits, requiring a match, which would refuse hints that are not
labels, and an empty answer that leaves a hint set."
  (tray-test--with-stub nil
    (tray-capture)
    (let (offered require-match)
      (cl-letf (((symbol-function 'completing-read)
                 (lambda (_prompt collection &optional _pred match &rest _)
                   (setq offered (all-completions "" collection)
                         require-match match)
                   "somewhere-new")))
        (tray-test--key "C-c C-h"))
      (should (equal offered '("arc" "mahaf" "idea")))
      (should (equal (alist-get 'argv (car (tray-test--calls "hints")))
                     '("hints" "--json")))
      (should-not require-match))
    (should (string-match-p "hint: somewhere-new"
                            (tray-test--render header-line-format)))
    (cl-letf (((symbol-function 'completing-read) (lambda (&rest _) "")))
      (tray-test--key "C-c C-h"))
    (should (string-match-p "hint: no hint"
                            (tray-test--render header-line-format)))
    (insert "Note")
    (tray-test--key "C-c C-c")
    (should (equal (alist-get 'argv (car (tray-test--calls "add")))
                   '("add" "--source" "emacs")))))

(ert-deftest tray-test-mode-follows-format ()
  "The capture buffer's major mode follows the configured format.
Org gives `org-mode'; md gives `markdown-mode' when defined and
`text-mode' otherwise, as does a failing config call.  Rejects a fixed
mode that ignores the configuration."
  (cl-flet ((mode-for (env)
              (tray-test--with-stub env
                (tray-capture)
                major-mode)))
    (should (eq (mode-for '("TRAY_STUB_FORMAT=org")) 'org-mode))
    (cl-letf (((symbol-function 'markdown-mode)
               (lambda ()
                 (interactive)
                 (kill-all-local-variables)
                 (setq major-mode 'markdown-mode))))
      (should (eq (mode-for '("TRAY_STUB_FORMAT=md")) 'markdown-mode))
      (should (eq (mode-for '("TRAY_STUB_FAIL=config")) 'markdown-mode)))
    (cl-letf (((symbol-function 'markdown-mode) nil))
      (should (eq (mode-for '("TRAY_STUB_FORMAT=md")) 'text-mode))
      (should (eq (mode-for '("TRAY_STUB_FAIL=config")) 'text-mode)))))

;;;; List

(defmacro tray-test--with-zone (zone &rest body)
  "Run BODY with the local time zone set to ZONE."
  (declare (indent 1))
  `(unwind-protect
       (progn (set-time-zone-rule ,zone) ,@body)
     (set-time-zone-rule nil)))

(defun tray-test--rows ()
  "Return the column vectors of the displayed rows, in display order."
  (save-excursion
    (goto-char (point-min))
    (let (rows)
      (while (not (eobp))
        (when-let* ((entry (tabulated-list-get-entry)))
          (push entry rows))
        (forward-line 1))
      (nreverse rows))))

(defun tray-test--goto-item (id)
  "Move point to the row of the item ID."
  (goto-char (point-min))
  (while (not (equal (alist-get 'id (tabulated-list-get-id)) id))
    (forward-line 1)
    (when (eobp)
      (error "No row for %s" id))))

(ert-deftest tray-test-list-columns ()
  "The list shows date, source, state, holds and text in that order.
The date is local time, the holds column says what the note holds with
its recording's duration, a pending transcript shows (transcribing) and
an empty first line falls back to the bracketed hint.  Rejects column
drift and UTC dates."
  (tray-test--with-zone "<+03>-3"
    (tray-test--with-stub nil
      (tray-list)
      (should (eq major-mode 'tray-list-mode))
      (should (equal (mapcar #'car tabulated-list-format)
                     '("Date" "Source" "State" "Holds" "Text")))
      (should (equal (tray-test--rows)
                     '(["2026-11-04 02:16" "cli" "open" ""
                        "Buy more coffee filters"]
                       ["2026-11-05 11:15" "phone" "open" "voice 0:42"
                        "(transcribing)"]
                       ["2026-11-07 22:02" "emacs" "open" "" "[karst]"])))
      (should (string-match-p
               "2026-11-05 11:15 +phone +open +voice 0:42 +(transcribing)"
               (buffer-string))))))

(ert-deftest tray-test-read-view-shows-transcripts-and-photos ()
  "RET on a row opens the note's read view: its transcript in full and
its photo, inline where images display and as a line naming the file
where they do not; TAB moves from part to part, `f' on the photo visits its raw file
where images do not display, and `e' the note's file.  Rejects a view without the transcript, a photo shown only
as a path where Emacs can display it, and a raw file out of reach."
  (tray-test--with-stub nil
    (tray-list)
    (tray-test--goto-item "20261105T081500Z-c3d4")
    (tray-test--key "RET")
    (should (eq major-mode 'tray-view-mode))
    (should (equal (alist-get 'argv (car (tray-test--calls "show")))
                   '("show" "20261105T081500Z-c3d4" "--json")))
    (let ((text (buffer-string))
          (photo (expand-file-name "fixtures/photo.png" tray-test--dir)))
      (should (string-search "Pick up the prints\n\nbefore the shop closes.\n" text))
      (should (string-search "Part 1: recording, audio/webm, 0:42, transcript done"
                             text))
      (should (string-search "Part 2: photo, image/png, 4x3" text))
      (unless (display-images-p)
        (should (string-search (format "[photo: %s]" photo) text)))
      (goto-char (point-min))
      (tray-test--key "TAB")
      (tray-test--key "TAB")
      (should (equal (alist-get 'kind (get-text-property (point) 'tray-part))
                     "image"))
      (let (visited)
        (cl-letf (((symbol-function 'find-file)
                   (lambda (file &rest _) (push file visited))))
          (tray-test--key "f")
          (tray-test--key "e"))
        (should (equal visited
                       (list "/srv/tray/items/20261105T081500Z-c3d4.md" photo)))))
    (cl-letf (((symbol-function 'display-images-p) (lambda (&rest _) t))
              ((symbol-function 'image-type-available-p) (lambda (_) t)))
      (revert-buffer)
      (let ((shown nil))
        (goto-char (point-min))
        (while (not (eobp))
          (when (eq (car-safe (get-text-property (point) 'display)) 'image)
            (setq shown (get-text-property (point) 'display)))
          (forward-char 1))
        (should shown)
        (should (equal (plist-get (cdr shown) :file)
                       (expand-file-name "fixtures/photo.png" tray-test--dir)))))))

(ert-deftest tray-test-view-takes-a-tail ()
  "`tray-view' given a note's four-character tail asks `tray show' once
with it and opens the note's view under its full ID, the same buffer the
list's RET opens.  Rejects a view named by what was typed, which a later
visit by the full ID would open a second time."
  (tray-test--with-stub nil
    (tray-view "c3d4")
    (should (eq major-mode 'tray-view-mode))
    (should (equal (buffer-name) "*tray: 20261105T081500Z-c3d4*"))
    (should (equal (mapcar (lambda (call) (alist-get 'argv call))
                           (tray-test--calls "show"))
                   '(("show" "c3d4" "--json"))))
    (should (string-search "Pick up the prints" (buffer-string)))))

(ert-deftest tray-test-list-discard-and-filter ()
  "`d' discards the item at point, and `/' filters rows until cleared.
Rejects discarding another row, discarding without the state option,
and a filter that cannot be cleared."
  (tray-test--with-stub nil
    (tray-list)
    (tray-test--goto-item "20261105T081500Z-c3d4")
    (cl-letf (((symbol-function 'y-or-n-p) (lambda (&rest _) t)))
      (tray-test--key "d"))
    (should (equal (mapcar (lambda (call) (alist-get 'argv call))
                           (tray-test--calls "triage"))
                   '(("triage" "20261105T081500Z-c3d4" "--state" "discarded"))))
    (should (equal (car (last (tray-test--log)))
                   '((argv "list" "--json"))))
    (cl-letf (((symbol-function 'read-string) (lambda (&rest _) "KARST")))
      (tray-test--key "/"))
    (should (equal (mapcar (lambda (row) (aref row 4)) (tray-test--rows))
                   '("[karst]")))
    (should (string-match-p "filter: KARST" (tray-test--render mode-line-process)))
    (cl-letf (((symbol-function 'read-string) (lambda (&rest _) "Phone")))
      (tray-test--key "/"))
    (should (equal (mapcar (lambda (row) (aref row 1)) (tray-test--rows))
                   '("phone")))
    (cl-letf (((symbol-function 'read-string) (lambda (&rest _) "")))
      (tray-test--key "/"))
    (should (= (length (tray-test--rows)) 3))
    (should-not mode-line-process)))

(ert-deftest tray-test-list-archives-and-shows-archived-notes ()
  "The list leaves archived notes out until `H' shows them, in their own
face after the open ones and with the mode line saying so.  `A' archives
the open note at point and unarchives the archived one, through `tray
archive' and `tray unarchive', and lists again.  Rejects archived notes
in the open view, an archive filed as a triage, and an archived note
`A' cannot bring back."
  (let ((listing (make-temp-file "tray-list" nil ".json")))
    (unwind-protect
        (tray-test--with-stub (list (concat "TRAY_STUB_LIST=" listing))
          (with-temp-file listing
            (insert "{\"items\":["
                    (mapconcat
                     (lambda (row)
                       (format "{\"id\":\"%s\",\"created\":\"2026-11-0%d\
T09:00:00Z\",\"source\":\"cli\",\"state\":\"%s\",\"first_line\":\"x\",\"parts\":[]}"
                               (car row) (cadr row) (caddr row)))
                     '(("20261101T090000Z-0001" 1 "filed")
                       ("20261102T090000Z-0002" 2 "archived")
                       ("20261103T090000Z-0003" 3 "open"))
                     ",")
                    "]}"))
          (cl-flet ((states () (mapcar (lambda (row) (aref row 2))
                                       (tray-test--rows))))
            (tray-list)
            (should (equal (states) '("open" "filed")))
            (tray-test--goto-item "20261103T090000Z-0003")
            (should (equal (tray-test--with-messages (tray-test--key "A"))
                           '("Tray: archived 20261103T090000Z-0003")))
            (tray-test--key "H")
            (should (equal (states) '("open" "archived" "filed")))
            (should (eq (get-text-property 0 'face (aref (cadr (tray-test--rows)) 2))
                        'tray-state-archived))
            (should (string-match-p "+archived"
                                    (tray-test--render mode-line-process)))
            (tray-test--goto-item "20261102T090000Z-0002")
            (tray-test--key "A")
            (tray-test--goto-item "20261101T090000Z-0001")
            (should-error (tray-test--key "A") :type 'user-error)
            (should (equal (mapcar (lambda (call) (alist-get 'argv call))
                                   (seq-filter
                                    (lambda (call)
                                      (member (car (alist-get 'argv call))
                                              '("archive" "unarchive" "triage")))
                                    (tray-test--log)))
                           '(("archive" "20261103T090000Z-0003")
                             ("unarchive" "20261102T090000Z-0002"))))
            (tray-test--key "H")
            (should (equal (states) '("open" "filed")))
            (should-not mode-line-process)))
      (delete-file listing))))

(ert-deftest tray-test-read-view-archives-its-note ()
  "`A' in the read view of an open note archives it and draws it again,
and of a filed note refuses without asking tray.  Rejects a read view
that cannot archive, and one that archives a triaged note."
  (tray-test--with-stub '("TRAY_STUB_STATE=open")
    (tray-view "c3d4")
    (tray-test--key "A")
    (should (equal (mapcar (lambda (call) (alist-get 'argv call))
                           (tray-test--calls "archive"))
                   '(("archive" "20261105T081500Z-c3d4"))))
    (should (= (length (tray-test--calls "show")) 2)))
  (tray-test--with-stub nil
    (tray-view "c3d4")
    (should-error (tray-test--key "A") :type 'user-error)
    (should-not (tray-test--calls "archive"))))

(ert-deftest tray-test-list-declined-discard ()
  "Declining the confirmation runs no triage.
Rejects discarding without consent."
  (tray-test--with-stub nil
    (tray-list)
    (tray-test--goto-item "20261103T231620Z-a1b2")
    (cl-letf (((symbol-function 'y-or-n-p) (lambda (&rest _) nil)))
      (tray-test--key "d"))
    (should-not (tray-test--calls "triage"))))

(ert-deftest tray-test-arc-target-opens-read-only ()
  "`a' in the list runs `arc journal show' on the item's arc target, its
address without the kind, and shows the answer in a read-only buffer; in
the read view it asks which of several arc targets, offering only arc's.
A failing arc shows its error.  Rejects rebuilding or reshaping the
address, offering other destinations' targets, and an editable copy of
the entry."
  (tray-test--with-stub nil
    (tray-list)
    (tray-test--goto-item "20261103T231620Z-a1b2")
    (tray-test--key "a")
    (let ((address "tray::20261108T202417Z-phone-scroll-performance-todo.md"))
      (should (equal (alist-get 'argv (car (tray-test--calls "journal")))
                     (list "journal" "show" address)))
      (should (equal (buffer-name) (format "*arc: %s*" address)))
      (should buffer-read-only)
      (should (string-prefix-p (format "# Entry %s\n" address) (buffer-string))))
    (with-current-buffer tray-list-buffer-name
      (tray-test--goto-item "20261105T081500Z-c3d4")
      (should-error (tray-test--key "a") :type 'user-error)
      (tray-test--key "RET"))
    (set-buffer "*tray: 20261105T081500Z-c3d4*")
    (let (offered)
      (cl-letf (((symbol-function 'completing-read)
                 (lambda (_prompt collection &rest _)
                   (setq offered collection)
                   "tray::evd-7f3k")))
        (tray-test--key "a"))
      (should (equal offered
                     '("tray::20261108T202417Z-phone-scroll-performance-todo.md"
                       "tray::evd-7f3k"))))
    (should (equal (buffer-name) "*arc: tray::evd-7f3k*"))
    (should (equal (alist-get 'argv (car (last (tray-test--calls "journal"))))
                   '("journal" "show" "tray::evd-7f3k")))))

(ert-deftest tray-test-arc-target-failure-is-reported ()
  "When arc fails, `a' signals arc's own message and opens no buffer.
Rejects an empty entry buffer standing for a failure."
  (tray-test--with-stub '("TRAY_STUB_FAIL=journal")
    (tray-list)
    (tray-test--goto-item "20261103T231620Z-a1b2")
    (let ((err (should-error (tray-test--key "a") :type 'user-error)))
      (should (string-match-p "arc: no journal entry at tray::" (cadr err))))
    (should-not (seq-some (lambda (buffer)
                            (string-prefix-p "*arc: " (buffer-name buffer)))
                          (buffer-list)))))

(defun tray-test--wait-until (predicate seconds)
  "Read events until PREDICATE returns non-nil or SECONDS pass.
Return PREDICATE's last value.  File notifications arrive as events,
which `sit-for' leaves unread in batch Emacs."
  (let ((deadline (+ (float-time) seconds))
        value)
    (while (and (not (setq value (funcall predicate)))
                (< (float-time) deadline))
      (read-event nil nil 0.01))
    value))

(ert-deftest tray-test-list-follows-the-items-directory ()
  "An open list refreshes itself once a file in the items directory
changes, keeping point on the item it was on although rows moved and
that item changed, and a killed list watches nothing.  Rejects a list
that refreshes only on demand."
  (skip-unless file-notify--library)
  (let* ((data-dir (make-temp-file "tray-data" t))
         (items (expand-file-name "items" data-dir))
         (listing (make-temp-file "tray-list" nil ".json"))
         (fixture (expand-file-name "fixtures/list.json" tray-test--dir))
         (tray-refresh-delay 0.02))
    (make-directory items)
    (copy-file fixture listing t)
    (unwind-protect
        (tray-test--with-stub (list (concat "TRAY_STUB_DATA_DIR=" data-dir)
                                    (concat "TRAY_STUB_LIST=" listing))
          (tray-list)
          (tray-test--goto-item "20261105T081500Z-c3d4")
          (should (= (length (tray-test--rows)) 3))
          (with-temp-file listing
            (insert-file-contents fixture)
            (goto-char (point-min))
            (search-forward "\"state\":\"open\"" nil nil 2)
            (replace-match "\"state\":\"filed\"")
            (goto-char (point-min))
            (search-forward "\"items\":[")
            (insert "{\"id\":\"20261102T090000Z-zz99\",\"created\":\"2026-11-02T09:00:00Z\","
                    "\"source\":\"cli\",\"state\":\"open\",\"first_line\":\"Older\"},\n"))
          (with-temp-file (expand-file-name "20261102T090000Z-zz99.md" items)
            (insert "changed"))
          (should (tray-test--wait-until
                   (lambda () (= (length (tray-test--rows)) 4)) 5))
          (should (equal (tray-list--id-at (point)) "20261105T081500Z-c3d4"))
          (should (equal (aref (tabulated-list-get-entry) 2) "filed"))
          (let ((buffer (current-buffer)))
            (should tray--watch)
            (let ((watch tray--watch))
              (kill-buffer buffer)
              (should-not (file-notify-valid-p watch)))))
      (delete-directory data-dir t)
      (delete-file listing))))

(ert-deftest tray-test-version-names-package-and-program ()
  "`tray-version' shows the header's release and what `tray --version' prints.
Rejects a version of its own apart from the `Version:' header, and a
command that leaves out the program's version."
  (let ((header (with-temp-buffer
                  (insert-file-contents (locate-library "tray.el"))
                  (re-search-forward "^;; Version: \\(.+\\)$")
                  (match-string 1))))
    (should (string-match-p "\\`[1-9][0-9]\\{3\\}\\.[1-9][0-9]?\\.[1-9][0-9]?\\(\\.[1-9][0-9]*\\)?\\'"
                            header))
    (should (equal tray-package-version header))
    (tray-test--with-stub nil
      (let ((shown (tray-test--with-messages (call-interactively #'tray-version))))
        (should (equal shown
                       (list (format "tray.el %s, tray 2026.11.9a0.dev3+g%s"
                                     header (make-string 40 ?0))))))
      (should (equal (car (tray-test--calls "--version"))
                     '((argv "--version")))))))

(ert-deftest tray-test-version-without-program ()
  "Without `tray-program' on the path, `tray-version' shows the package's alone.
Rejects an error for a missing program."
  (let ((tray-program "tray-test-no-such-program"))
    (should (equal (tray-test--with-messages (tray-version))
                   (list (format "tray.el %s" tray-package-version))))))

;;;; Photo orientation

(defun tray-test--photo-shown (name)
  "Return the image the read view shows for the fixture photo NAME.
Images count as displayable, so the image spec is built in batch Emacs too."
  (cl-letf (((symbol-function 'display-images-p) (lambda (&rest _) t))
            ((symbol-function 'image-type-available-p) (lambda (_) t)))
    (with-temp-buffer
      (tray-view--image
       (list (cons 'path (expand-file-name (concat "fixtures/" name)
                                           tray-test--dir))))
      (let ((shown (get-text-property (point-min) 'display)))
        (should (eq (car-safe shown) 'image))
        (cdr shown)))))

(defun tray-test--photo-transform (name)
  "Return the photo NAME as shown: (ROTATION FLIP MAX-WIDTH MAX-HEIGHT)."
  (let ((image (tray-test--photo-shown name)))
    (list (plist-get image :rotation)
          (plist-get image :flip)
          (plist-get image :max-width)
          (plist-get image :max-height))))

(ert-deftest tray-test-photo-turned-by-its-orientation ()
  "A JPEG tagged to turn 90 degrees clockwise, big-endian as Pillow and
many cameras write it, or 270 little-endian, shows turned so, fitting
600 by 800 before the quarter turn so it still shows within 800 by 600.
Rejects a photo shown sideways for want of `:rotation', a big-endian tag
lost by reading its two-byte value as four, and a turned photo fitted
to unswapped sides."
  (should (equal (tray-test--photo-transform "photo-orientation-6.jpg")
                 '(90 nil 600 800)))
  (should (equal (tray-test--photo-transform "photo-orientation-8.jpg")
                 '(270 nil 600 800))))

(ert-deftest tray-test-photo-mirrored-by-its-orientation ()
  "A JPEG tagged orientation 5, a quarter turn and a mirror, shows turned
90 degrees and flipped.  Rejects a mirrored orientation shown unmirrored
or turned the wrong way."
  (should (equal (tray-test--photo-transform "photo-orientation-5.jpg")
                 '(90 t 600 800))))

(ert-deftest tray-test-photo-upright-unturned ()
  "A JPEG tagged upright, one without Exif and a PNG show unturned at 800
by 600.  Rejects a rotation or flip added to a photo that needs none."
  (dolist (name '("photo-orientation-1.jpg" "photo-no-exif.jpg" "photo.png"))
    (should (equal (tray-test--photo-transform name) '(nil nil 800 600)))))

(ert-deftest tray-test-photo-unparsable-exif-shows ()
  "A JPEG whose Exif cannot be parsed shows unturned, with no error.
Rejects the read view failing on the parser's `exif-error'."
  (should (equal (tray-test--photo-transform "photo-broken-exif.jpg")
                 '(nil nil 800 600))))

;;;; Photo view

(defmacro tray-test--with-photo-open (photo &rest body)
  "Open the fixture PHOTO from the note's read view with RET, then run BODY.
Images count as displayable, so the photo's buffer opens in batch Emacs
too.  The files visited along the way are bound to `visited'."
  (declare (indent 1))
  `(tray-test--with-stub (list (concat "TRAY_STUB_PHOTO=" ,photo))
     (cl-letf (((symbol-function 'display-images-p) (lambda (&rest _) t))
               ((symbol-function 'image-type-available-p) (lambda (_) t)))
       (let ((visited nil))
         (cl-letf (((symbol-function 'find-file)
                    (lambda (file &rest _) (push file visited))))
           (tray-view "20261105T081500Z-c3d4")
           (tray-test--key "TAB")
           (tray-test--key "TAB")
           (tray-test--key "RET")
           ,@body)))))

(defun tray-test--photo-view-transform ()
  "Return the photo the current buffer shows: (ROTATION FLIP SCALE MAX-WIDTH
MAX-HEIGHT)."
  (let ((shown (get-text-property (point-min) 'display)))
    (should (eq (car-safe shown) 'image))
    (mapcar (lambda (property) (plist-get (cdr shown) property))
            '(:rotation :flip :scale :max-width :max-height))))

(ert-deftest tray-test-photo-opens-standing ()
  "RET on a JPEG tagged big-endian to turn 90 degrees opens it in a buffer
of its own, turned as in the read view and fitting the window, its sides
swapped for the quarter turn.  Rejects the raw file visited in
`image-mode', whose Exif reading loses the big-endian tag and shows the
photo sideways, and a photo fitted to unswapped sides."
  (tray-test--with-photo-open "photo-orientation-6.jpg"
    (should-not visited)
    (should (eq major-mode 'tray-photo-mode))
    (should (equal (buffer-name) "*tray: 20261105T081500Z-c3d4 part 2*"))
    (should (equal (tray-test--photo-view-transform)
                   (list 90 nil 1 (window-body-height nil t)
                         (window-body-width nil t))))))

(ert-deftest tray-test-photo-zooms-fits-and-reaches-its-file ()
  "In a photo's buffer `+' and `-' zoom by a quarter, keeping the turn and
mirror, `0' fits the window again, a window that changes size refits the
photo, `f' visits the raw file, `w' copies its name and `q' closes the
buffer.  Rejects a zoom that drops the photo's orientation, a photo left
at its old size, the raw file out of reach and a buffer `q' leaves."
  (tray-test--with-photo-open "photo-orientation-5.jpg"
    (let ((file (expand-file-name "fixtures/photo-orientation-5.jpg"
                                  tray-test--dir))
          (width (window-body-width nil t))
          (height (window-body-height nil t)))
      (should (equal (tray-test--photo-view-transform)
                     (list 90 t 1 height width)))
      (tray-test--key "+")
      (should (equal (tray-test--photo-view-transform)
                     (list 90 t 1.25 (round (* 1.25 height))
                           (round (* 1.25 width)))))
      (tray-test--key "-")
      (tray-test--key "-")
      (should (equal (tray-test--photo-view-transform)
                     (list 90 t 0.8 (round (* 0.8 height))
                           (round (* 0.8 width)))))
      (tray-test--key "0")
      (should (equal (tray-test--photo-view-transform)
                     (list 90 t 1 height width)))
      (let ((window (split-window-below)))
        (should (< (window-body-height nil t) height))
        (run-hook-with-args 'window-size-change-functions (selected-window))
        (should (equal (tray-test--photo-view-transform)
                       (list 90 t 1 (window-body-height nil t)
                             (window-body-width nil t))))
        (delete-window window))
      (tray-test--key "f")
      (should (equal visited (list file)))
      (tray-test--key "w")
      (should (equal (current-kill 0) file))
      (let ((buffer (current-buffer)))
        (tray-test--key "q")
        (should-not (buffer-live-p buffer))))))

;;;; Keys and playback

(defconst tray-test--player
  (expand-file-name "player/mpv" tray-test--dir)
  "The stub player, which answers as mpv does on its socket.")

(defmacro tray-test--with-player (player &rest body)
  "Run BODY with `tray-audio-player' set to PLAYER, stopping playback after."
  (declare (indent 1))
  `(let ((tray-audio-player ,player))
     (unwind-protect
         (progn ,@body)
       (tray-stop))))

(defun tray-test--players ()
  "Return the live player processes."
  (seq-filter (lambda (process)
                (and (process-live-p process)
                     (string-prefix-p "tray-audio" (process-name process))))
              (process-list)))

(defun tray-test--player-line ()
  "Return the player's line above the current buffer, or nil without one."
  (and tab-line-format (tray-test--render tab-line-format)))

(defun tray-test--wait-for-line (regexp)
  "Wait until the player's line matches REGEXP; return non-nil if it does."
  (tray-test--wait-until
   (lambda ()
     (when-let* ((line (tray-test--player-line)))
       (string-match-p regexp line)))
   5))

(defun tray-test--commands ()
  "Return the commands the stub player was sent, without the observations."
  (seq-remove (lambda (command) (equal (car command) "observe_property"))
              (mapcar (lambda (call) (cdr (alist-get 'argv call)))
                      (tray-test--calls "command"))))

(ert-deftest tray-test-moving-keys-only-move ()
  "In the list and the read view `n', `p', `j' and `k' move point a line
and start no player.  Rejects a movement key that plays a recording."
  (tray-test--with-stub nil
    (tray-test--with-player (list tray-test--player)
      (tray-list)
      (tray-test--goto-item "20261105T081500Z-c3d4")
      (dolist (keys '(("n" . "20261107T190205Z-e5f6")
                      ("p" . "20261105T081500Z-c3d4")
                      ("j" . "20261107T190205Z-e5f6")
                      ("k" . "20261105T081500Z-c3d4")))
        (tray-test--key (car keys))
        (should (equal (tray-list--id-at (point)) (cdr keys))))
      (tray-test--key "RET")
      (goto-char (point-min))
      (dolist (keys '(("n" . 2) ("j" . 3) ("p" . 2) ("k" . 1)))
        (tray-test--key (car keys))
        (should (= (line-number-at-pos) (cdr keys))))
      (should-not (tray-test--players))
      (should-not tray--playback))))

(ert-deftest tray-test-one-recording-plays-with-its-line ()
  "`P' plays the note's recording and a line above the buffer follows it:
position, duration and the note.  `P' again pauses that player rather
than starting another, `.' seeks, and `s' stops it and clears the line
and the row's mark.  Rejects a second player for the same recording,
playback with nothing showing it, and a player left running by `s'."
  (tray-test--with-stub nil
    (tray-test--with-player (list tray-test--player "--no-video")
      (tray-list)
      (tray-test--goto-item "20261105T081500Z-c3d4")
      (should-not (tray-test--player-line))
      (tray-test--key "P")
      (should (tray-test--wait-for-line "▶ 0:05 .* 0:42  (transcribing) .*pause"))
      (should (equal (aref (tabulated-list-get-entry) 3) "▶ voice 0:42"))
      (should (equal (tray-list--id-at (point)) "20261105T081500Z-c3d4"))
      (let ((argv (alist-get 'argv (car (tray-test--calls "play")))))
        (should (equal (nth 1 argv) "--no-video"))
        (should (equal (car (last argv))
                       (concat "/srv/tray/blobs/" (make-string 64 ?a) ".webm"))))
      (tray-test--key "P")
      (should (tray-test--wait-for-line "resume"))
      (should-not (string-search "▶" (tray-test--player-line)))
      (tray-test--key ".")
      (should (tray-test--wait-for-line " 0:10 "))
      (tray-test--key ",")
      (should (tray-test--wait-for-line " 0:05 "))
      (should (equal (tray-test--commands)
                     '(("cycle" "pause")
                       ("seek" "5" "relative")
                       ("seek" "-5" "relative"))))
      (should (= (length (tray-test--calls "play")) 1))
      (should (= (length (tray-test--players)) 1))
      (tray-test--key "s")
      (should-not (tray-test--players))
      (should-not (tray-test--player-line))
      (should (equal (aref (tabulated-list-get-entry) 3) "voice 0:42")))))

(ert-deftest tray-test-playing-another-recording-replaces-the-first ()
  "`P' on a second note stops the first recording and plays that note's,
and the read view shows the same line.  Rejects two recordings playing
at once."
  (let ((listing (make-temp-file "tray-list" nil ".json")))
    (unwind-protect
        (tray-test--with-stub (list (concat "TRAY_STUB_LIST=" listing))
          (with-temp-file listing
            (insert-file-contents
             (expand-file-name "fixtures/list.json" tray-test--dir))
            (search-forward "\"parts\":[]")
            (replace-match
             (concat "\"parts\":[{\"kind\":\"audio\",\"duration\":7,"
                     "\"transcript\":\"done\",\"path\":\"/srv/tray/blobs/other.webm\"}]")
             t t))
          (tray-test--with-player (list tray-test--player)
            (tray-list)
            (tray-test--goto-item "20261105T081500Z-c3d4")
            (tray-test--key "P")
            (should (tray-test--wait-for-line "0:05 .*(transcribing)"))
            (tray-test--goto-item "20261103T231620Z-a1b2")
            (tray-test--key "P")
            (should (tray-test--wait-for-line "0:05 .*Buy more coffee filters"))
            (should (= (length (tray-test--players)) 1))
            (should (equal (mapcar (lambda (call)
                                     (car (last (alist-get 'argv call))))
                                   (tray-test--calls "play"))
                           (list (concat "/srv/tray/blobs/" (make-string 64 ?a)
                                         ".webm")
                                 "/srv/tray/blobs/other.webm")))
            (should (equal (mapcar (lambda (row) (aref row 3)) (tray-test--rows))
                           '("▶ voice 0:07" "voice 0:42" "")))
            (tray-test--key "RET")
            (should (eq major-mode 'tray-view-mode))
            (should (string-search "Buy more coffee filters"
                                   (tray-test--player-line)))))
      (delete-file listing))))

(ert-deftest tray-test-finished-recording-clears-its-line ()
  "When the player exits by itself the line goes and its socket's
directory with it.  Rejects a line that outlives its player."
  (tray-test--with-stub nil
    (tray-test--with-player (list tray-test--player)
      (tray-list)
      (tray-test--goto-item "20261105T081500Z-c3d4")
      (tray-test--key "P")
      (should (tray-test--wait-for-line "0:05"))
      (let ((directory (file-name-directory
                        (tray--playback-socket tray--playback))))
        (should (file-directory-p directory))
        (tray-seek-forward 100)
        (should (tray-test--wait-until (lambda () (not tray--playback)) 5))
        (should-not (tray-test--player-line))
        (should-not (file-exists-p directory))))))

(ert-deftest tray-test-other-player-only-starts-and-stops ()
  "A player that is not mpv plays and stops, shows the recording's
length, and refuses to pause without starting a second player.  Rejects
a pause that spawns the recording again."
  (tray-test--with-stub nil
    (tray-test--with-player (list "python3" tray-test--player)
      (tray-list)
      (tray-test--goto-item "20261105T081500Z-c3d4")
      (tray-test--key "P")
      (let ((line (tray-test--player-line)))
        (should (string-match-p "▶ 0:42  (transcribing) +s stop" line))
        (should-not (string-search "pause" line)))
      (should-error (tray-test--key "P") :type 'user-error)
      (should-error (tray-test--key ".") :type 'user-error)
      (should (= (length (tray-test--players)) 1))
      (tray-test--key "s")
      (should-not (tray-test--players)))))

(ert-deftest tray-test-playback-stops-with-the-last-tray-buffer ()
  "Killing a tray buffer leaves the recording playing while another tray
buffer remains, and killing the last one stops it.  Rejects a player
running with no buffer left to show or stop it."
  (tray-test--with-stub nil
    (tray-test--with-player (list tray-test--player)
      (tray-list)
      (tray-test--goto-item "20261105T081500Z-c3d4")
      (tray-test--key "P")
      (tray-test--key "RET")
      (should (eq major-mode 'tray-view-mode))
      (kill-buffer)
      (should (= (length (tray-test--players)) 1))
      (kill-buffer tray-list-buffer-name)
      (should-not (tray-test--players))
      (should-not tray--playback))))

(ert-deftest tray-test-q-kills-buffer-and-window ()
  "`q' kills the buffer and deletes its window, keeping a frame's only
window, and `C-c C-k' kills the buffer and keeps the window.  Rejects a
`q' that buries the buffer or leaves its window behind."
  (tray-test--with-stub nil
    (save-window-excursion
      (delete-other-windows)
      (tray-list)
      (tray-test--key "q")
      (should-not (get-buffer tray-list-buffer-name))
      (should (one-window-p))
      (select-window (split-window))
      (tray-list)
      (tray-test--key "q")
      (should-not (get-buffer tray-list-buffer-name))
      (should (one-window-p))
      (select-window (split-window))
      (tray-list)
      (tray-test--key "RET")
      (tray-test--key "C-c C-k")
      (should-not (seq-some (lambda (buffer)
                              (string-prefix-p "*tray: " (buffer-name buffer)))
                            (buffer-list)))
      (should (= (count-windows) 2)))))

(ert-deftest tray-test-list-sorts-by-state-and-remembers ()
  "The list opens sorted by state, open before filed before done before
discarded, whatever order tray lists them in.  `o' sorts by the next
column, `r' reverses it, and a list opened after the first was killed is
sorted as that one was left.  Rejects states in alphabetical order and a
sort forgotten with its buffer."
  (let ((listing (make-temp-file "tray-list" nil ".json")))
    (unwind-protect
        (tray-test--with-stub (list (concat "TRAY_STUB_LIST=" listing))
          (with-temp-file listing
            (insert "{\"items\":["
                    (mapconcat
                     (lambda (state)
                       (format "{\"id\":\"%s\",\"created\":\"2026-11-0%d\
T09:00:00Z\",\"source\":\"cli\",\"state\":\"%s\",\"first_line\":\"x\",\"parts\":[]}"
                               (car state) (cadr state) (car state)))
                     '(("discarded" 1) ("done" 2) ("open" 3) ("filed" 4)) ",")
                    "]}"))
          (cl-flet ((states () (mapcar (lambda (row) (aref row 2))
                                       (tray-test--rows))))
            (tray-list)
            (should (equal (states) '("open" "filed" "done" "discarded")))
            (tray-test--key "r")
            (should (equal (states) '("discarded" "done" "filed" "open")))
            (tray-test--key "o")
            (should (equal tabulated-list-sort-key '("Date")))
            (should (equal (states) '("discarded" "done" "open" "filed")))
            (tray-test--key "r")
            (should (equal (states) '("filed" "open" "done" "discarded")))
            (tray-test--key "q")
            (should-not (get-buffer tray-list-buffer-name))
            (tray-list)
            (should (equal tabulated-list-sort-key '("Date" . t)))
            (should (equal (states) '("filed" "open" "done" "discarded")))))
      (delete-file listing))))

(ert-deftest tray-test-q-deletes-the-list-frame ()
  "In a frame named for the list, `q' on its only window deletes the
frame once no tray buffer is left, and keeps it while one is or under
another name.  Rejects a list frame left open and empty by `q'."
  (tray-test--with-stub nil
    (save-window-excursion
      (delete-other-windows)
      (tray-list)
      (should-not (tray-test--with-frame-name "work" (tray-test--key "q")))
      (tray-list)
      (tray-test--key "RET")
      (delete-other-windows)
      (should-not (tray-test--with-frame-name "tray-list" (tray-test--key "q")))
      (should (eq major-mode 'tray-list-mode))
      (should (equal (tray-test--with-frame-name "tray-list" (tray-test--key "q"))
                     (list (selected-frame)))))))

(ert-deftest tray-test-read-view-follows-the-items-directory ()
  "An open read view redraws itself once a file in the items directory
changes and its note is no longer as drawn.  Rejects a read view that
shows a stale note until `g'."
  (skip-unless file-notify--library)
  (let* ((data-dir (make-temp-file "tray-data" t))
         (items (expand-file-name "items" data-dir))
         (tray-refresh-delay 0.02))
    (make-directory items)
    (unwind-protect
        (tray-test--with-stub (list (concat "TRAY_STUB_DATA_DIR=" data-dir))
          (tray-view "c3d4")
          (should (string-search "filed" (buffer-string)))
          (let ((inhibit-read-only t))
            (setf (alist-get 'state tray-view--item) "open")
            (erase-buffer))
          (with-temp-file (expand-file-name "20261105T081500Z-c3d4.md" items)
            (insert "changed"))
          (should (tray-test--wait-until
                   (lambda () (string-search "filed" (buffer-string))) 5)))
      (delete-directory data-dir t))))

(provide 'tray-test)
;;; tray-test.el ends here
