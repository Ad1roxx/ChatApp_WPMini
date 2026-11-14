/**
 * GroupMembers - who is in a group, and (for those who may) adding and removing.
 *
 * Everyone who can see the group sees the list. Only an admin, or the group's
 * creator while still a member (canManageGroup), gets Remove and Add; for anyone
 * else those controls are absent, not disabled. The server decides each request
 * (server/routes/groups.js); this keeps the page from offering what it would refuse,
 * and shows the server's own words when it refuses anyway.
 */

import { useState, useEffect } from 'react';
import { useAuth } from '../context/AuthContext';
import { useToast } from './Toast';
import Avatar from './Avatar';
import Button from './Button';
import ConfirmDialog from './ConfirmDialog';
import { RoleBadge } from './Badge';
import { canManageGroup, addableToGroup } from '../lib/groups';
import styles from './GroupMembers.module.css';

const idOf = (x) => String(x?._id || x || '');

export default function GroupMembers({ group, onGroupChange }) {
  const { dbUser, authFetch } = useAuth();
  const toast = useToast();
  const [users, setUsers] = useState([]);
  const [mentorships, setMentorships] = useState([]);
  const [removing, setRemoving] = useState(null); // the member whose removal awaits confirmation
  const [busy, setBusy] = useState(false);

  const canManage = canManageGroup(group, dbUser);
  const isMentor = dbUser?.role === 'mentor';

  // Only someone who can manage needs the people to pick from.
  useEffect(() => {
    if (!canManage) return;
    authFetch('/api/users?exclude=me')
      .then((res) => (res.ok ? res.json() : []))
      .then(setUsers)
      .catch(() => {});
  }, [canManage, authFetch]);

  useEffect(() => {
    if (!canManage || !isMentor) return;
    authFetch('/api/mentorships?status=active')
      .then((res) => (res.ok ? res.json() : []))
      .then(setMentorships)
      .catch(() => {});
  }, [canManage, isMentor, authFetch]);

  /** Send a change; on 200 the response is the updated group, otherwise say why. */
  const change = async (path, options, failure) => {
    setBusy(true);
    try {
      const res = await authFetch(`/api/groups/${group._id}/members${path}`, options);
      if (res.ok) {
        onGroupChange(await res.json());
      } else {
        const body = await res.json().catch(() => ({}));
        toast.error(body.error || failure);
      }
    } catch (err) {
      console.error('Error changing group members:', err);
      toast.error(failure);
    } finally {
      setBusy(false);
    }
  };

  const confirmRemove = () => {
    const member = removing;
    setRemoving(null);
    if (member) change(`/${idOf(member)}`, { method: 'DELETE' }, 'Could not remove that person');
  };

  const addable = canManage ? addableToGroup(dbUser, users, mentorships, group) : [];
  const members = group?.members || [];

  return (
    <section className={styles.panel} aria-label="Group members">
      <ul className={styles.list}>
        {members.map((m) => {
          const id = idOf(m);
          const isMe = id === String(dbUser?._id);
          return (
            <li key={id} className={styles.row}>
              <Avatar src={m.photoURL} name={m.displayName || ''} size="xs" />
              <span className={styles.name}>
                {m.displayName || 'Someone'}
                {isMe ? ' (you)' : ''}
                {idOf(group.createdBy) === id && (
                  <span className={styles.creator}> (created the group)</span>
                )}
              </span>
              {m.role && <RoleBadge role={m.role} />}
              {canManage && !isMe && (
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={busy}
                  aria-label={`Remove ${m.displayName || 'this person'}`}
                  onClick={() => setRemoving(m)}
                >
                  Remove
                </Button>
              )}
            </li>
          );
        })}
      </ul>

      {canManage && (
        <div className={styles.add}>
          <h3 className={styles.heading}>Add people</h3>
          {addable.length === 0 ? (
            <p className={styles.muted}>
              {dbUser?.role === 'admin'
                ? 'Everyone is already in this group.'
                : 'You can add your own active mentees. All of them are already in this group, or you have none.'}
            </p>
          ) : (
            <ul className={styles.list}>
              {addable.map((u) => (
                <li key={u._id} className={styles.row}>
                  <Avatar src={u.photoURL} name={u.displayName || ''} size="xs" />
                  <span className={styles.name}>{u.displayName}</span>
                  <Button
                    size="sm"
                    variant="primary"
                    disabled={busy}
                    aria-label={`Add ${u.displayName}`}
                    onClick={() =>
                      change('', { method: 'POST', body: JSON.stringify({ userId: u._id }) }, 'Could not add that person')
                    }
                  >
                    Add
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <ConfirmDialog
        open={Boolean(removing)}
        title={`Remove ${removing?.displayName || 'this person'} from ${group?.name || 'this group'}?`}
        description="They will stop seeing this group and its messages at once."
        confirmLabel="Remove"
        destructive
        onConfirm={confirmRemove}
        onCancel={() => setRemoving(null)}
      />
    </section>
  );
}
