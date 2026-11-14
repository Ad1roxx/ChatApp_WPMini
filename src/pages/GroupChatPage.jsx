/**
 * GroupChatPage - Real-time group chat
 *
 * A near-mirror of ChatPage, but for a group:
 * 1. Load group info + message history via REST
 * 2. Join the group's Socket.IO room (join-group)
 * 3. Send via 'send-group-message'; render on the 'new-group-message'
 *    broadcast (the server echoes our own message back to the room, so we
 *    do NOT optimistically add it here)
 * 4. Typing indicators via 'group-typing' / 'group-user-typing'
 * 5. Leave the room on unmount (leave-group)
 *
 * Shares Chat.module.css with ChatPage — the transcript, bubbles and
 * composer are the same thing in both. Only the sender labels above
 * incoming messages and the multi-person typing line are group-specific.
 */

import { useState, useRef, useEffect, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { useToast } from '../components/Toast';
import { useAuth } from '../context/AuthContext';
import { useConversations } from '../context/ConversationsContext';
import AppShell from '../components/AppShell';
import Avatar from '../components/Avatar';
import { PageLoader } from '../components/Loading';
import { SendIcon } from '../components/Icons';
import styles from './Chat.module.css';
import { mayHaveEarlier, earlierPath, withEarlier, placeOf, restorePlace } from '../lib/history';
import { useNotSent, restoredText } from '../lib/notSent';
import { isGroupMember } from '../lib/groups';
import Button from '../components/Button';
import GroupMembers from '../components/GroupMembers';
import groupStyles from './GroupChatPage.module.css';

export default function GroupChatPage() {
  const { groupId } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const { dbUser, socket, authFetch } = useAuth();
  const { markGroupRead } = useConversations();

  // Every member's high-water mark, keyed by user id — the raw material for
  // "seen by" under your own last message.
  const [reads, setReads] = useState({});

  const [group, setGroup] = useState(null);
  const [membersOpen, setMembersOpen] = useState(false);
  const [messages, setMessages] = useState([]);
  const [newMessage, setNewMessage] = useState('');
  const [typingUsers, setTypingUsers] = useState({});  // senderId -> displayName
  const [loading, setLoading] = useState(true);
  // Whether the server may hold messages earlier than the ones on screen.
  const [hasEarlier, setHasEarlier] = useState(false);
  // A message the server refused for being sent too quickly goes back in the box.
  // The server says which text it refused, so it is that message and not merely
  // the last one typed (lib/notSent.js).
  const putBack = useCallback((refusedText) => {
    setNewMessage((current) => restoredText(current, refusedText));
  }, []);
  const notSent = useNotSent(socket, putBack);

  // Where the view was when earlier messages were asked for, so it can be put back.
  const keepPlaceRef = useRef(null);
  const transcriptRef = useRef(null);

  const messagesEndRef = useRef(null);
  const typingTimeoutRef = useRef(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    if (keepPlaceRef.current) {
      restorePlace(transcriptRef.current, keepPlaceRef.current);
      keepPlaceRef.current = null;
      return;
    }
    scrollToBottom();
  }, [messages, typingUsers]);

  /** Fetch the page before the earliest message on screen and put it in front. */
  const loadEarlier = async () => {
    if (messages.length === 0) return;
    try {
      const res = await authFetch(earlierPath(`/api/groups/${groupId}/messages`, messages));
      if (!res.ok) return;
      const earlier = await res.json();
      setHasEarlier(mayHaveEarlier(earlier));
      keepPlaceRef.current = placeOf(transcriptRef.current);
      setMessages((prev) => withEarlier(earlier, prev));
    } catch (err) {
      console.error('Error fetching earlier group messages:', err);
    }
  };

  /**
   * Effect: fetch group info + message history.
   *
   * We reuse GET /api/groups?userId=<me> and find this group in the list
   * (it's populated with member names), then load its messages.
   */
  useEffect(() => {
    const fetchData = async () => {
      if (!dbUser) return;
      try {
        // Group info (name + members) — find it among the user's groups
        // Your own groups; for an admin, every group (groups are private).
        const groupsRes = await authFetch('/api/groups');
        if (groupsRes.ok) {
          const myGroups = await groupsRes.json();
          setGroup(myGroups.find((g) => g._id === groupId) || null);
        }

        // Who has read how far. Fetched once; kept current by `group-receipt`.
        authFetch(`/api/groups/${groupId}/reads`)
          .then((r) => (r.ok ? r.json() : []))
          .then((rows) =>
            setReads(
              Object.fromEntries(rows.map((r) => [String(r.userId), r.lastReadAt]))
            )
          )
          .catch(() => {});

        // Message history
        const msgRes = await authFetch(
          `/api/groups/${groupId}/messages`
        );
        if (msgRes.ok) {
          const page = await msgRes.json();
          setMessages(page);
          setHasEarlier(mayHaveEarlier(page));
        }
      } catch (err) {
        console.error('Error fetching group chat data:', err);
      } finally {
        setLoading(false);
      }
    };

    fetchData();
  }, [dbUser, groupId, authFetch]);

  /**
   * Look up a member's display name from the loaded group.
   *
   * Declared ABOVE the effect below, which calls it from its typing handler.
   * It used to sit after that effect, which worked — the handler only runs on
   * socket events, long after render — but it reads as a use-before-declare
   * and the linter flags it as one. Ordering it properly costs nothing.
   */
  const memberName = (userId) => {
    const m = group?.members?.find((mem) => (mem._id || mem) === userId);
    return m?.displayName || 'Someone';
  };

  /**
   * Effect: join the room and wire up live events.
   */
  useEffect(() => {
    if (!socket || !dbUser) return;

    // Join this group's Socket.IO room
    socket.emit('join-group', groupId);

    // Opening the group is reading it. Mirrors ChatPage's `mark-read`: once
    // on arrival for the backlog, and again per message below.
    socket.emit('mark-group-read', { groupId });
    markGroupRead(groupId);

    const handleNewMessage = (message) => {
      if (message.group !== groupId) return;  // ignore other groups
      setMessages((prev) => {
        if (prev.some((m) => m._id === message._id)) return prev;  // dedupe
        return [...prev, message];
      });

      // You are looking at it, so it is read — and telling the server is what
      // moves your mark past it and puts you in everyone else's receipts.
      if ((message.sender?._id || message.sender) !== dbUser._id) {
        socket.emit('mark-group-read', { groupId });
      }
      // Clear that sender's typing indicator once their message arrives
      setTypingUsers((prev) => {
        const next = { ...prev };
        delete next[message.sender?._id];
        return next;
      });
    };

    const handleTyping = ({ groupId: gId, senderId }) => {
      if (gId !== groupId || senderId === dbUser._id) return;
      const name = memberName(senderId);
      setTypingUsers((prev) => ({ ...prev, [senderId]: name }));
    };

    const handleStopTyping = ({ groupId: gId, senderId }) => {
      if (gId !== groupId) return;
      setTypingUsers((prev) => {
        const next = { ...prev };
        delete next[senderId];
        return next;
      });
    };

    /** Someone else read up to here — their name joins the "seen by" line. */
    const handleReceipt = ({ groupId: gId, userId, lastReadAt }) => {
      if (gId !== groupId) return;
      setReads((prev) => ({ ...prev, [String(userId)]: lastReadAt }));
    };

    // Taken out of this group, or left it in another tab: the server has already
    // stopped sending its messages here, so say so and go back to the list.
    const handleRemoved = (payload) => {
      if (String(payload?.groupId) !== String(groupId)) return;
      toast.info('You are no longer in that group');
      navigate('/groups');
    };

    // Added to, or the membership changed, somewhere else: take the group as the server has it.
    const refetchGroup = async () => {
      try {
        const res = await authFetch('/api/groups');
        if (!res.ok) return;
        const found = (await res.json()).find((g) => g._id === groupId);
        if (found) setGroup(found);
      } catch (err) {
        console.error('Error refreshing group:', err);
      }
    };
    // Somebody was added, removed or left. The event carries only the group id;
    // the members come from the server, asked again.
    const handleMembersChanged = (payload) => {
      if (String(payload?.groupId) !== String(groupId)) return;
      refetchGroup();
    };

    socket.on('group-added', refetchGroup);
    socket.on('group-members-changed', handleMembersChanged);
    socket.on('group-removed', handleRemoved);
    socket.on('group-receipt', handleReceipt);
    socket.on('new-group-message', handleNewMessage);
    socket.on('group-user-typing', handleTyping);
    socket.on('group-user-stop-typing', handleStopTyping);

    return () => {
      socket.emit('leave-group', groupId);
      socket.off('group-added', refetchGroup);
      socket.off('group-members-changed', handleMembersChanged);
      socket.off('group-removed', handleRemoved);
      socket.off('group-receipt', handleReceipt);
      socket.off('new-group-message', handleNewMessage);
      socket.off('group-user-typing', handleTyping);
      socket.off('group-user-stop-typing', handleStopTyping);
      if (typingTimeoutRef.current) clearTimeout(typingTimeoutRef.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [socket, dbUser, groupId, group]);

  const sendMessage = (e) => {
    e.preventDefault();
    if (!newMessage.trim() || !socket || !dbUser) return;

    // No senderId — the server knows who this socket is.
    socket.emit('send-group-message', {
      groupId,
      text: newMessage.trim()
    });

    setNewMessage('');
    socket.emit('group-stop-typing', { groupId });
  };

  const handleInputChange = (e) => {
    setNewMessage(e.target.value);
    if (!socket || !dbUser) return;

    socket.emit('group-typing', { groupId });

    if (typingTimeoutRef.current) clearTimeout(typingTimeoutRef.current);
    typingTimeoutRef.current = setTimeout(() => {
      socket.emit('group-stop-typing', { groupId });
    }, 2000);
  };

  const formatTime = (timestamp) => {
    if (!timestamp) return '';
    return new Date(timestamp).toLocaleTimeString([], {
      hour: '2-digit',
      minute: '2-digit'
    });
  };

  // Build the "X is typing..." line from the typingUsers map
  const typingNames = Object.values(typingUsers);
  const typingLabel =
    typingNames.length === 0
      ? ''
      : typingNames.length === 1
      ? `${typingNames[0]} is typing…`
      : `${typingNames.slice(0, 2).join(', ')}${
          typingNames.length > 2 ? ' and others' : ''
        } are typing…`;

  if (loading) {
    return <PageLoader label="Loading group" />;
  }

  const memberCount = group?.members?.length || 0;

  /**
   * Who has read your most recent message.
   *
   * Only your own last one carries a receipt, for the same reason WhatsApp
   * only ticks yours: "who has seen this" is a question you ask about
   * something you sent. Rendering it on every message would be a wall of
   * names restating the same set.
   */
  const myLastMessage = [...messages]
    .reverse()
    .find((m) => (m.sender?._id || m.sender) === dbUser?._id);

  const seenBy = myLastMessage
    ? (group?.members || [])
        .filter((m) => {
          const id = String(m._id || m);
          if (id === String(dbUser?._id)) return false;
          const mark = reads[id];
          return mark && new Date(mark) >= new Date(myLastMessage.timestamp);
        })
        .map((m) => m.displayName || 'Someone')
    : [];

  const others = memberCount - 1;
  const seenLabel =
    seenBy.length === 0
      ? null
      : seenBy.length === others
        ? 'Seen by everyone'
        : seenBy.length <= 2
          ? `Seen by ${seenBy.join(' and ')}`
          : `Seen by ${seenBy.slice(0, 2).join(', ')} and ${seenBy.length - 2} more`;

  return (
    <AppShell
      variant="flush"
      backTo="/groups"
      title={group?.name || 'Group'}
      subtitle={typingLabel || `${memberCount} member${memberCount === 1 ? '' : 's'}`}
      leading={
        <span className={groupStyles.groupAvatar} aria-hidden="true">
          {group?.name?.charAt(0)?.toUpperCase() || 'G'}
        </span>
      }
      actions={
        /* Overlapping member avatars: the one thing the title bar could not
           already say. The name and the member count live in the bar itself,
           so repeating them here would print both twice. */
        <span className={groupStyles.members}>
          <Button
            size="sm"
            variant="secondary"
            aria-expanded={membersOpen}
            onClick={() => setMembersOpen((open) => !open)}
          >
            Members
          </Button>
          {group?.members?.slice(0, 5).map((m) => (
            <Avatar
              key={m._id || m}
              src={m.photoURL}
              name={m.displayName}
              size="xs"
              className={groupStyles.memberAvatar}
            />
          ))}
          {memberCount > 5 && (
            <span className={groupStyles.memberOverflow}>+{memberCount - 5}</span>
          )}
        </span>
      }
    >
      {membersOpen && group && <GroupMembers group={group} onGroupChange={setGroup} />}
      <div className={styles.chat}>
        {/* Transcript */}
        <div className={styles.transcript} ref={transcriptRef}>
          {hasEarlier && messages.length > 0 && (
            <button type="button" className={styles.earlier} onClick={loadEarlier}>
              Show earlier messages
            </button>
          )}
          {messages.length === 0 ? (
            <div className={styles.emptyChat}>
              <p className={styles.emptyTitle}>No messages yet</p>
              <p className={styles.emptyHint}>Start the conversation.</p>
            </div>
          ) : (
            messages.map((msg, index) => {
              const senderId = msg.sender?._id || msg.sender;
              const isMine = senderId === dbUser._id;

              return (
                <div
                  key={msg._id || index}
                  className={[styles.row, isMine ? styles.rowMine : styles.rowTheirs].join(' ')}
                >
                  <div
                    className={[styles.bubble, isMine ? styles.mine : styles.theirs].join(' ')}
                  >
                    {/* Sender name above incoming messages only — on your own
                        messages it would just repeat who you are. */}
                    {!isMine && (
                      <span className={groupStyles.sender}>
                        {msg.sender?.displayName || 'Unknown'}
                      </span>
                    )}
                    <span className={styles.text}>{msg.text}</span>
                    <span className={styles.meta}>
                      <time>{formatTime(msg.timestamp)}</time>
                    </span>
                  </div>
                </div>
              );
            })
          )}

          {/* Right-aligned under your own last message, where the "Sent" /
              "Seen" line sits in the 1-to-1 chat. */}
          {seenLabel && <p className={groupStyles.seenLine}>{seenLabel}</p>}

          {typingLabel && <p className={groupStyles.typingLine}>{typingLabel}</p>}

          <div ref={messagesEndRef} />
        </div>

        {/* An admin may read any group and is not a member of it, so cannot post. */}
        {group && !isGroupMember(group, dbUser?._id) && (
          <p className={styles.notSent} role="note">
            You are viewing this group as an admin. Only its members can post in it.
          </p>
        )}

        {/* Shown when the server refused a message for being sent too quickly. */}
        {notSent && (
          <p className={styles.notSent} role="alert">
            {notSent}
          </p>
        )}

        {/* Composer */}
        <form onSubmit={sendMessage} className={styles.composer}>
          <input
            type="text"
            value={newMessage}
            onChange={handleInputChange}
            placeholder="Write a message…"
            className={styles.input}
            aria-label="Message"
          />
          <button
            type="submit"
            className={styles.send}
            disabled={!newMessage.trim()}
            aria-label="Send message"
          >
            <SendIcon size={17} />
          </button>
        </form>
      </div>
    </AppShell>
  );
}
