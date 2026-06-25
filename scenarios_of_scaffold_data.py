def detect_mobile_scaffolding(image, model):
    results = model(image)

    # ABELS =  ['Missing Guardrail', 'mobile_scaffold_no_outtrigger', 'mobile_scaffold_outtrigger', 'worker_with_helmet', 'worker_without_helmet']
    # 0 = Missing Guardrail, 1 = mobile_scaffold_no_outtrigger, 2 = mobile_scaffold_outtrigger, 3 = worker_with_helmet, 4 = worker_without_helmet

    worker_with_helmet = []
    worker_without_helmet = []
    mobile_scaffold_outrigger = []
    finalStatus = "Safe"
    finalMessage = []
    total_no_person_on_scaffolding = 0
    if len(results) > 0:
        for result in results:
            for (x0, y0, x1, y1, confi, clas) in result.boxes.data:
                # print("sibtain zadi",x0, y0, x1, y1, confi, clas)
                if confi > 0.55:
                    box = [int(x0), int(y0), int(x1 - x0), int(y1 - y0)]
                    box2 = [int(x0), int(y0), int(x1), int(y1)]
                    if int(clas) == 0:
                        cv2.rectangle(image, box, (0, 0, 255), 2)
                        cv2.putText(image, "Missing Guardrail {:.2f}".format(confi), (box[0], box[1] - 10),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                                    (255, 0, 0), 2)
                        finalStatus = "UnSafe"
                        finalMessage.append("Missing Guardrail")
                    elif int(clas) == 1:
                        cv2.rectangle(image, box, (0, 0, 255), 2)
                        cv2.putText(image, "mobile_scaffold_no_outtrigger {:.2f}".format(confi), (box[0], box[1] - 10),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                                    (255, 0, 0), 2)
                        finalStatus = "UnSafe"
                        finalMessage.append("No outrigger")
                        mobile_scaffold_outrigger.append(box2)
                    elif int(clas) == 2:
                        cv2.rectangle(image, box, (0, 255, 0), 2)
                        cv2.putText(image, "mobile_scaffold_outtrigger {:.2f}".format(confi), (box[0], box[1] - 10),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                                    (0, 128, 0), 2)
                        mobile_scaffold_outrigger.append(box2)
                    elif int(clas) == 3:
                        cv2.rectangle(image, box, (0, 128, 0), 2)
                        cv2.putText(image, "worker_with_helmet {:.2f}".format(confi), (box[0], box[1] - 10),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                                    (0, 128, 0), 2)
                        worker_with_helmet.append(box2)
                    elif int(clas) == 4:
                        cv2.rectangle(image, box, (255,0,0), 2)
                        cv2.putText(image, "worker_without_helmet {:.2f}".format(confi), (box[0], box[1] - 10),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                                    (255, 0, 0), 2)
                        finalStatus = "UnSafe"

                        finalMessage.append("Missing Helmet")

        #if finalStatus == "Safe":
        for scaff_box in mobile_scaffold_outrigger:
            for per_box in worker_with_helmet:
                if int(scaff_box[0]) < int(per_box[0]) and int(per_box[2]) < int(scaff_box[2]):
                    top_y_scaffolding = scaff_box[1]
                    bottom_y_scaffolding = scaff_box[3]
                    center_y_scaffolding = int((top_y_scaffolding + bottom_y_scaffolding) / 2)
                    if center_y_scaffolding >= per_box[3] :
                        total_no_person_on_scaffolding = total_no_person_on_scaffolding + 1

        if total_no_person_on_scaffolding > 2:
            finalStatus = "UnSafe"
            finalMessage.append(f"{total_no_person_on_scaffolding} Worker")

        if finalStatus != "Safe":
            cv2.putText(image, f"{finalStatus} : {finalMessage} ", (20, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 0),
                        2)
        else:
            cv2.putText(image, f"{finalStatus} : Safe Behavior ", (20, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 128, 0),
                        2)

    return image