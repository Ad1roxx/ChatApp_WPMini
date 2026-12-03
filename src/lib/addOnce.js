/**
 * Put a record you have just created at the top of a list, unless it is there.
 *
 * The page that creates something hears about it twice: the reply to its own
 * request, and the live update sent to both people. Either can arrive first. One
 * already in the list is kept, because a live copy is never older than the reply.
 */
export const addOnce = (list, item) => (list.some((x) => x._id === item._id) ? list : [item, ...list]);
