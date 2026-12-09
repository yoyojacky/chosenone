import secrets

PARTICIPANT_COUNT = 25
GROUP_COUNT = 5
GROUP_SIZE = 5


def secure_tickets():
    group_sizes = [GROUP_SIZE for _ in range(GROUP_COUNT)]
    tickets = [
        group_number
        for group_number, size in enumerate(group_sizes, start=1)
        for _ in range(size)
    ]
    secrets.SystemRandom().shuffle(tickets)
    return group_sizes, tickets
