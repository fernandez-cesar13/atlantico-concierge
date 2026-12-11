# Tool descriptions

Each `## name` section is the description the model receives for that tool (spec 8.1 and 8.3). The argument schemas are generated from the Pydantic models in `services/agent/src/agent/tools/schemas.py`.

## check_availability
Check room availability and the total price for concrete dates and guests. Use it whenever the guest asks about availability or the price of a stay; never quote room prices from memory or from documents. Dates are YYYY-MM-DD and must be concrete: turn relative dates into dates and confirm them with the guest first. Ages of children are not needed. The answer lists the room options with `total_price` (taxes included) and the cancellation policy; quote those totals exactly.

## create_booking_request
Create a booking request that reception will confirm by email within 24 hours; nothing is charged. Call it only after you have (1) checked availability for these exact dates and guests, (2) summarised to the guest the dates, room type, number of guests, rate plan, total price and cancellation policy, and (3) received an explicit "yes" from the guest in their latest message. You also need the guest's first name, last name and email. Set `accepted_cancellation_policy` to true only if the guest accepted the cancellation policy. The server rejects the call if the guest has not confirmed after the last quote.

## get_booking
Look up an existing booking. Needs the booking code (format HAV-YYYY-NNNN) and the guest's last name, both given by the guest. If the answer is `booking_not_found`, say that no booking matches those details and ask the guest to check them; never reveal whether the code exists.

## request_late_checkout
Request a late check-out for a confirmed booking. Needs the booking code, the guest's last name and the requested departure time (HH:MM). The answer says whether it is approved, at what time and the fee (paid at reception), or why it is denied.

## create_handoff
Pass the case to reception staff, who will contact the guest. Use it without asking for complaints (`complaint`) and for safety or medical issues (`safety`, urgency `high`), including a lost or stolen room key, a door that does not lock or a stranger in the room, and tell the guest you did it. For questions you cannot answer (`unanswered_question`) or booking problems (`booking_issue`), first offer it, and call it only after the guest accepts and gives a way to reach them (email or room number). `guest_contact` holds only details the guest gave in this conversation. `summary` is a short factual description for staff. Never promise compensation. The answer gives the case number (`ticket_id`) and `guest_message`, which tells you what to promise the guest about the follow-up.
